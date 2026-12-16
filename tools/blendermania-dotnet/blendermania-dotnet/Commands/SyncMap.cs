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
    /// <summary>Mirror: replace the items of the previous export (manifest). RemoveAll: remove every item first.</summary>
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
    public Dictionary<string, string> Info { get; set; } = new();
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
    /// <summary>where the previous manifest came from (MapManifest.Read status)</summary>
    public string PreviousManifest { get; set; } = "";
    public string OutputPath { get; set; } = "";
}

/// <summary>
/// Mirrors Blender placements into a map. Items written by an earlier export are recognised by the manifest in the
/// manifest (MapManifest, exact model + transform), removed and replaced by the current placements; all other items stay.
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
        var previous = MapManifest.Read(map, input.ManifestDir, out var status);
        report.PreviousManifest = status;
        var removeAll = input.Mode.Equals("RemoveAll", StringComparison.OrdinalIgnoreCase);

        // 1. remove the items of the previous export (or all items)
        var owned = new Dictionary<string, int>();
        foreach (var e in previous?.Placements ?? [])
            owned[e.Key] = owned.GetValueOrDefault(e.Key) + 1;
        var ownedKeys = new HashSet<string>(owned.Keys);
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

        var manifest = new MapManifest { Info = input.Info };
        foreach (var p in input.Placements)
        {
            var key = MapPlacementKey.Of(p.Model.Id.Replace('/', '\\'), p.Position, p.YawPitchRoll, p.Pivot);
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
        var stale = (previous?.Embedded ?? []).Where(n => !current.Contains(n)).ToList();
        if (!string.IsNullOrEmpty(input.ItemsDir) && map.EmbeddedZipData is { Length: > 0 })
        {
            using var embeddedZip = map.OpenReadEmbeddedZipData();
            var shadowing = embeddedZip.Entries.Select(e => e.FullName)
                .Where(n => !current.Contains(n) && !stale.Contains(n, StringComparer.OrdinalIgnoreCase) &&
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
            var used = new HashSet<(string, int)>();
            foreach (var clip in input.Clips)
            {
                var clips = MapClipGroups.Get(map, clip.Group)?.Clips ?? [];
                var index = -1;
                for (var i = 0; i < clips.Count && index < 0; i++)
                    if (!used.Contains((clip.Group, i)) && (clips[i].Clip?.Name ?? "") == clip.Name)
                        index = i;
                if (index < 0)
                {
                    Console.WriteLine($"WARNING: MediaTracker clip '{clip.Name}' ({clip.Group}) is not in the map (create clips in the game editor)");
                    continue;
                }
                used.Add((clip.Group, index));
                clips[index].Trigger.Coords = clip.Coords.Select(c => new Int3(c[0], c[1], c[2])).Distinct().ToList();
                report.ClipsUpdated++;
            }
        }

        if (!string.IsNullOrEmpty(input.MapName))
            map.MapName = input.MapName;
        manifest.Write(map, input.ManifestDir);
        return report;
    }
}
