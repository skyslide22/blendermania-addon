using System.IO.Compression;
using System.Text.Json;
using GBX.NET;
using GBX.NET.Engines.Game;

namespace blendermania_dotnet;

public class MapEmbedIn
{
    /// <summary>File on disk.</summary>
    public string Path { get; set; } = "";
    /// <summary>Name inside the map: "Items/..." with forward slashes.</summary>
    public string Name { get; set; } = "";
}

public class SyncMapPayload
{
    public string MapPath { get; set; } = "";
    public string OutputPath { get; set; } = "";
    /// <summary>Mirror: replace the items of the previous export of this Source. RemoveAll: remove every item first.</summary>
    public string Mode { get; set; } = "Mirror";
    public string? MapName { get; set; }
    public List<MapPlacementIn> Placements { get; set; } = [];
    /// <summary>MediaTracker clips (InGame / EndRace group) whose trigger cells are replaced (matched by name; others untouched).
    /// null: clips are not touched.</summary>
    public List<MapClipTriggerIn>? Clips { get; set; }
    public List<MapEmbedIn> Embed { get; set; } = [];
    /// <summary>Items folder: embedded copies of items that exist there (and copies under the Blendermania cache) are
    /// removed, so the game loads the user's current item (it embeds it again on save). Empty: kept.</summary>
    public string ItemsDir { get; set; } = "";
    /// <summary>The exporting map collection: only its own items are replaced, those of other .blends stay.</summary>
    public MapExportSource Source { get; set; } = new();
    /// <summary>Folder of the manifest files (MapManifest), Maps/_Blendermania/MapManifests.</summary>
    public string ManifestDir { get; set; } = "";
}

public class SyncMapReport
{
    public int Added { get; set; }
    public int Unchanged { get; set; }
    public int Removed { get; set; }
    public int RemovedOthers { get; set; }
    /// <summary>Game editor items taken over by imported placements (Replaces).</summary>
    public int Adopted { get; set; }
    public int ChangedInGame { get; set; }
    public int SkippedDuplicates { get; set; }
    public int Embedded { get; set; }
    /// <summary>Stale embedded copies removed (cache paths, copies of local items).</summary>
    public int EmbeddedDropped { get; set; }
    public int ClipsUpdated { get; set; }
    public int ItemsInMap { get; set; }
    /// <summary>Items other .blends exported into the map, kept.</summary>
    public int KeptOtherBlends { get; set; }
    /// <summary>Id the export was stored under (new when the .blend is a copy of the one that has the id).</summary>
    public string Source { get; set; } = "";
    /// <summary>.blend of the previous export when it has another name (renamed, or a copy).</summary>
    public string PreviousBlend { get; set; } = "";
    /// <summary>previous export of this source: "file", "missing" (its file is not here: other computer, deleted), "none"</summary>
    public string PreviousManifest { get; set; } = "";
    public string OutputPath { get; set; } = "";
}

/// <summary>
/// Mirrors the placements of one map collection into a map. Items written by its earlier export are recognised by its
/// manifest (MapManifest, exact model + transform), removed and replaced by the current placements; all other items stay,
/// also those other .blends exported. A placement (uid) another .blend exported and this one now has (map import) changes
/// its owner.
/// Prints a SyncMapReport json line.
/// </summary>
public class SyncMap : ICommand
{
    public const string COMMAND_NAME = "sync-map";

    public static Task<int> Execute(string payload)
    {
        var json = File.Exists(payload) ? File.ReadAllText(payload) : payload;
        var input = JsonSerializer.Deserialize<SyncMapPayload>(json, Constants.CommonJsonSerializerOptions)
            ?? throw new Exception("Invalid json");
        if (!File.Exists(input.MapPath))
        {
            Console.WriteLine($"Map not found: {input.MapPath}");
            return Task.FromResult((int)ExitCodes.InvalidPayload);
        }

        var gbx = Gbx.Parse<CGameCtnChallenge>(input.MapPath);
        var map = gbx.Node;
        map.AnchoredObjects ??= [];
        var report = Run(map, input);

        var output = string.IsNullOrEmpty(input.OutputPath) ? input.MapPath : input.OutputPath;
        gbx.Save(output);
        report.OutputPath = output;
        report.ItemsInMap = map.AnchoredObjects.Count;
        Console.WriteLine(JsonSerializer.Serialize(report));
        return Task.FromResult((int)ExitCodes.Success);
    }

    static SyncMapReport Run(CGameCtnChallenge map, SyncMapPayload input)
    {
        var report = new SyncMapReport();
        var source = input.Source;
        var uids = input.Placements.Select(p => p.Uid).Concat(source.TakenUids).Where(u => u != "").ToHashSet();
        var manifests = MapManifests.Read(map, input.ManifestDir);
        var missing = manifests.IsMissing(source);
        var previous = manifests.Of(source);
        var previousBlend = previous?.Info.GetValueOrDefault("blend") ?? "";
        if (previousBlend != "" && previousBlend != (source.Info.GetValueOrDefault("blend") ?? ""))
        {
            // a copy of the .blend that shares no placement with the previous export: another set of items
            if (input.Placements.Count > 0 && previous!.Placements.Count > 0 && !previous.Placements.Any(e => uids.Contains(e.Uid)))
            {
                previous = null;
                source.Id = "";
            }
            else
                report.PreviousBlend = previousBlend;
        }
        if (source.Id == "" || source.Id.Length > 32 || source.Id.Any(c => !char.IsAsciiLetterOrDigit(c)))
            source.Id = Guid.NewGuid().ToString("N")[..12];
        report.Source = source.Id;
        report.PreviousManifest = previous != null ? "file" : missing ? "missing" : "none";
        var others = manifests.Found.Where(m => m != previous).ToList();
        var removeAll = input.Mode.Equals("RemoveAll", StringComparison.OrdinalIgnoreCase);

        // 1. remove the items of the previous export (or all items)
        var owned = new Dictionary<string, int>();
        foreach (var e in previous?.Placements ?? [])
            owned[e.Key] = owned.GetValueOrDefault(e.Key) + 1;
        // placements other .blends exported that this one has now
        var claimed = new Dictionary<string, int>();
        foreach (var e in others.SelectMany(m => m.Placements).Where(e => uids.Contains(e.Uid)))
            claimed[e.Key] = claimed.GetValueOrDefault(e.Key) + 1;
        // own manifest not here: at least the unmoved items are recognised, so the new manifest has them again
        if (missing)
        {
            var foreign = others.SelectMany(m => m.Placements).Select(e => e.Key).ToHashSet();
            foreach (var p in input.Placements)
                if (KeyOf(p) is var key && !foreign.Contains(key))
                    claimed.TryAdd(key, 1);
        }
        var ownedKeys = new HashSet<string>(owned.Keys.Concat(claimed.Keys));
        var adopt = new Dictionary<string, int>();
        foreach (var p in input.Placements)
            if (!string.IsNullOrEmpty(p.Replaces))
                adopt[p.Replaces] = adopt.GetValueOrDefault(p.Replaces) + 1;
        var adoptedKeys = new HashSet<string>(adopt.Keys);

        var keep = new List<CGameCtnAnchoredObject>();
        foreach (var o in map.AnchoredObjects!)
        {
            var key = MapPlacementKey.Of(o);
            if (owned.TryGetValue(key, out var n) && n > 0)
            {
                owned[key] = n - 1;
                report.Removed++;
            }
            else if (claimed.TryGetValue(key, out var c) && c > 0)
            {
                claimed[key] = c - 1;
                report.Removed++;
            }
            else if (adopt.TryGetValue(key, out var a) && a > 0)
            {
                adopt[key] = a - 1;
                report.Adopted++;
            }
            else if (removeAll)
                report.RemovedOthers++;
            else
                keep.Add(o);
        }
        report.ChangedInGame = owned.Values.Sum();
        map.AnchoredObjects.Clear();
        foreach (var o in keep) map.AnchoredObjects.Add(o);

        // 2. place, never twice at the exact same spot
        var existing = new Dictionary<string, int>();
        foreach (var o in keep)
            existing[MapPlacementKey.Of(o)] = existing.GetValueOrDefault(MapPlacementKey.Of(o)) + 1;

        var kept = new Dictionary<string, int>(existing);
        foreach (var e in others.SelectMany(m => m.Placements).Where(e => !uids.Contains(e.Uid)))
            if (kept.TryGetValue(e.Key, out var n) && n > 0)
            {
                kept[e.Key] = n - 1;
                report.KeptOtherBlends++;
            }

        var manifest = new MapManifest { Info = source.Info, Source = source.Id };
        foreach (var p in input.Placements)
        {
            var key = KeyOf(p);
            if (existing.TryGetValue(key, out var n) && n > 0)
            {
                existing[key] = n - 1;
                report.SkippedDuplicates++;
                continue;
            }
            existing[key] = 0;

            var o = map.PlaceAnchoredObject(
                new Ident(p.Model.Id.Replace('/', '\\'), new Id(26), p.Model.Author),
                new Vec3(p.Position[0], p.Position[1], p.Position[2]),
                new Vec3(p.YawPitchRoll[0], p.YawPitchRoll[1], p.YawPitchRoll[2]),
                new Vec3(p.Pivot[0], p.Pivot[1], p.Pivot[2]));
            PlacementParams.Apply(o, p.Params);

            var entry = new MapManifestEntry
            {
                Uid = p.Uid,
                Model = o.ItemModel.Id,
                Position = MapPlacementKey.Arr(o.AbsolutePositionInMap),
                YawPitchRoll = MapPlacementKey.Arr(o.YawPitchRoll),
                Pivot = MapPlacementKey.Arr(o.PivotPosition),
            };
            manifest.Placements.Add(entry);
            report.Added++;
            if (ownedKeys.Contains(entry.Key) || adoptedKeys.Contains(entry.Key))
                report.Unchanged++;
        }

        // 3. embedded files: drop the ones the previous export added and no longer used, add/replace the current
        var current = new HashSet<string>(input.Embed.Select(e => e.Name), StringComparer.OrdinalIgnoreCase);
        // manifests of other .blends whose placements all moved here: their files too
        var emptied = others.Where(m => m.Placements.Count > 0 && m.Placements.All(e => uids.Contains(e.Uid))).ToList();
        var used = others.Except(emptied).SelectMany(m => m.Embedded).ToHashSet(StringComparer.OrdinalIgnoreCase);
        // files of other .blends unknown (manifest not here): nothing is dropped, the game cleans up when it saves
        var stale = manifests.Missing.Any(s => s != source.Id) ? [] : emptied.Append(previous).SelectMany(m => m?.Embedded ?? [])
            .Where(n => !current.Contains(n) && !used.Contains(n)).Distinct(StringComparer.OrdinalIgnoreCase).ToList();
        if (!string.IsNullOrEmpty(input.ItemsDir) && map.EmbeddedZipData is { Length: > 0 })
        {
            using var embeddedZip = map.OpenReadEmbeddedZipData();
            var shadowing = embeddedZip.Entries.Select(e => e.FullName)
                .Where(n => !current.Contains(n) && !used.Contains(n) && !stale.Contains(n, StringComparer.OrdinalIgnoreCase) &&
                            (n.StartsWith("Items/_Blendermania/Cache/", StringComparison.OrdinalIgnoreCase) ||
                             ReadMap.ExistsInItems(n, input.ItemsDir)))
                .ToList();
            report.EmbeddedDropped = shadowing.Count;
            stale.AddRange(shadowing);
        }
        if (stale.Count > 0 || input.Embed.Count > 0)
        {
            map.UpdateEmbeddedZipData(zip =>
            {
                foreach (var name in stale)
                    zip.GetEntry(name)?.Delete();
                foreach (var e in input.Embed)
                {
                    zip.GetEntry(e.Name)?.Delete();
                    zip.CreateEntryFromFile(e.Path, e.Name, CompressionLevel.Optimal);
                }
            });
        }
        manifest.Embedded = input.Embed.Select(e => e.Name).ToList();
        report.Embedded = manifest.Embedded.Count;

        // 4. MediaTracker trigger cells
        if (input.Clips is { Count: > 0 })
        {
            var usedClips = new HashSet<(string, int)>();
            foreach (var clip in input.Clips)
            {
                var clips = MapClipGroups.Get(map, clip.Group)?.Clips ?? [];
                var index = -1;
                for (var i = 0; i < clips.Count && index < 0; i++)
                    if (!usedClips.Contains((clip.Group, i)) && (clips[i].Clip?.Name ?? "") == clip.Name)
                        index = i;
                if (index < 0)
                {
                    Console.WriteLine($"WARNING: MediaTracker clip '{clip.Name}' ({clip.Group}) is not in the map (create clips in the game editor)");
                    continue;
                }
                usedClips.Add((clip.Group, index));
                clips[index].Trigger.Coords = clip.Coords.Select(c => new Int3(c[0], c[1], c[2])).Distinct().ToList();
                report.ClipsUpdated++;
            }
        }

        if (!string.IsNullOrEmpty(input.MapName))
            map.MapName = input.MapName;
        foreach (var m in others.Where(m => m.Placements.Any(e => uids.Contains(e.Uid))))
        {
            m.Placements.RemoveAll(e => uids.Contains(e.Uid));
            if (emptied.Contains(m))
                m.Remove(map);
            else
                m.Write(map, input.ManifestDir);
        }
        previous?.Remove(map);
        manifest.Write(map, input.ManifestDir);
        return report;
    }

    static string KeyOf(MapPlacementIn p) => MapPlacementKey.Of(p.Model.Id.Replace('/', '\\'), p.Position, p.YawPitchRoll, p.Pivot);
}
