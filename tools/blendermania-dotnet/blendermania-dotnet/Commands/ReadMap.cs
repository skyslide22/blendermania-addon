using System.Text.Json;
using GBX.NET;
using GBX.NET.Engines.Game;

namespace blendermania_dotnet;

public class ReadMapPayload
{
    public string MapPath { get; set; } = "";
    /// <summary>Json output file, empty: printed to stdout.</summary>
    public string OutputPath { get; set; } = "";
    /// <summary>Also list the blocks (can be many).</summary>
    public bool Blocks { get; set; }
    /// <summary>Folder the embedded files are extracted to (zip paths kept: &lt;folder&gt;/Items/...), empty: not extracted.
    /// Unchanged files are not rewritten (their mtime stays, so cached item info stays valid).</summary>
    public string ExtractEmbeddedTo { get; set; } = "";
    /// <summary>Items folder: embedded "Items/..." files that exist there are not extracted (a copy inside Items would
    /// shadow the user's own item in the game, which then loads and re-embeds the stale copy).</summary>
    public string ItemsDir { get; set; } = "";
    /// <summary>Folder of the manifest files (MapManifest).</summary>
    public string ManifestDir { get; set; } = "";
    /// <summary>Map collection that asks (Update From Map): its placements are marked Own in the manifest.</summary>
    public MapExportSource Source { get; set; } = new();
}

/// <summary>Map content for Blendermania (map import, export checks): info, items, manifest, embedded files.</summary>
public class ReadMap : ICommand
{
    public const string COMMAND_NAME = "read-map";

    public static Task<int> Execute(string payload)
    {
        var json = File.Exists(payload) ? File.ReadAllText(payload) : payload;
        var input = JsonSerializer.Deserialize<ReadMapPayload>(json, Constants.CommonJsonSerializerOptions)
            ?? throw new Exception("Invalid json");
        if (!File.Exists(input.MapPath))
        {
            Console.WriteLine($"Map not found: {input.MapPath}");
            return Task.FromResult((int)ExitCodes.InvalidPayload);
        }

        var map = Gbx.ParseNode<CGameCtnChallenge>(input.MapPath);
        var embedded = new List<string>();
        var extracted = new List<string>();
        var extractErrors = new List<string>();
        if (map.EmbeddedZipData is { Length: > 0 })
        {
            using var zip = map.OpenReadEmbeddedZipData();
            embedded.AddRange(zip.Entries.Select(e => e.FullName));
            if (!string.IsNullOrEmpty(input.ExtractEmbeddedTo))
                ExtractEmbedded(zip, input.ExtractEmbeddedTo, input.ItemsDir, extracted, extractErrors);
        }

        var manifests = MapManifests.Read(map, input.ManifestDir);
        var manifest = manifests.Found.Count > 0 ? manifests.Merged(map, input.Source) : null;
        var result = new
        {
            map.MapName,
            map.MapUid,
            Author = map.AuthorLogin,
            Size = map.Size is { } s ? new[] { s.X, s.Y, s.Z } : null,
            Decoration = map.Decoration?.Id,
            Items = (map.AnchoredObjects ?? []).Select(o => new
            {
                Model = new { o.ItemModel.Id, Collection = o.ItemModel.Collection.ToString(), o.ItemModel.Author },
                Position = MapPlacementKey.Arr(o.AbsolutePositionInMap),
                YawPitchRoll = MapPlacementKey.Arr(o.YawPitchRoll),
                Pivot = MapPlacementKey.Arr(o.PivotPosition),
                o.Flags,
                o.Scale,
                Params = PlacementParams.Read(o),
                // waypoint data as stored (chunk values + script traits): import / diagnostics
                Waypoint = o.WaypointSpecialProperty is { } w ? new
                {
                    w.Tag, w.Order, w.Spawn,
                    Traits = w.ScriptMetadata?.Traits.ToDictionary(t => t.Key, t => t.Value?.ToString() ?? "") ,
                } : null,
            }),
            // blocks (map import context): grid blocks by Coord (32x8x32 units) + Direction, free blocks by position
            Blocks = input.Blocks ? (map.GetBlocks() ?? []).Where(b => b.Name != "Grass").Select(b => new
            {
                b.Name,
                Coord = new[] { b.Coord.X, b.Coord.Y, b.Coord.Z },
                Direction = (int)b.Direction,
                b.IsGround,
                b.IsFree,
                b.IsGhost,
                b.IsClip,
                Position = b.AbsolutePositionInMap is { } p ? MapPlacementKey.Arr(p) : null,
                YawPitchRoll = b.YawPitchRoll is { } r ? MapPlacementKey.Arr(r) : null,
            }).ToList() : null,
            // MediaTracker clips of the trigger groups (InGame, EndRace) with their trigger cells (1/3 block in x and z).
            // Intro / Podium / Ambiance are single clips without triggers.
            Clips = MapClipGroups.All(map).SelectMany(g => g.Group.Clips.Select(c => new
            {
                Group = g.Name,
                Name = c.Clip?.Name ?? "",
                Coords = (c.Trigger.Coords ?? []).Select(v => new[] { v.X, v.Y, v.Z }).ToList(),
                Condition = c.Trigger.Condition.ToString(),
                c.Trigger.ConditionValue,
            })).ToList(),
            // json of the last Blendermania exports, all .blends together (MapManifest, format 1 whatever was stored), null without
            Manifest = manifest != null ? JsonSerializer.Serialize(manifest) : null,
            // "missing": the asking collection's own (or an old version's) manifest file is not here; "partial": files of
            // other .blends are not here (exported on another computer), their items look like game editor items
            ManifestStatus = manifests.IsMissing(input.Source) ? "missing" : manifests.Missing.Count > 0 ? "partial"
                : manifest != null ? "file" : "none",
            Embedded = embedded,
            // zip paths of the files now in ExtractEmbeddedTo (Item.Gbx and the shared parts they reference)
            Extracted = extracted,
            ExtractErrors = extractErrors,
            // texture mod of the map (Skins/Stadium/Mod/<FilePath>), null without mod
            Mod = map.ModPackDesc is { } mod && (!string.IsNullOrEmpty(mod.FilePath) || !string.IsNullOrEmpty(mod.LocatorUrl))
                ? new { mod.FilePath, Url = mod.LocatorUrl ?? "" } : null,
        };
        var text = JsonSerializer.Serialize(result);
        if (string.IsNullOrEmpty(input.OutputPath))
            Console.WriteLine(text);
        else
            File.WriteAllText(input.OutputPath, text);
        return Task.FromResult((int)ExitCodes.Success);
    }

    /// <summary>embedded zip -> folder, zip paths kept (items reference their shared parts relatively)</summary>
    static void ExtractEmbedded(System.IO.Compression.ZipArchive zip, string folder, string itemsDir, List<string> extracted,
        List<string> errors)
    {
        var root = Path.GetFullPath(folder);
        var rootPrefix = root.TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar) + Path.DirectorySeparatorChar;
        foreach (var entry in zip.Entries)
        {
            if (string.IsNullOrEmpty(entry.Name))
                continue;                                    // folder entry
            if (!entry.FullName.StartsWith("Items/", StringComparison.OrdinalIgnoreCase))
                continue;                                    // blocks etc.: the importer only uses items (a block file inside Items hung the game)
            if (entry.FullName.StartsWith("Items/_Blendermania/Cache/", StringComparison.OrdinalIgnoreCase))
                continue;                                    // copy of an earlier extracted copy: would nest caches inside Items
            if (ExistsInItems(entry.FullName, itemsDir))
                continue;                                    // the user has it: no shadowing copy
            var target = Path.GetFullPath(Path.Combine(root, entry.FullName));
            if (!target.StartsWith(rootPrefix, StringComparison.OrdinalIgnoreCase))
            {
                errors.Add($"{entry.FullName}: path outside the folder, skipped");
                continue;
            }
            try
            {
                using var ms = new MemoryStream();
                using (var s = entry.Open())
                    s.CopyTo(ms);
                var bytes = ms.ToArray();
                var info = new FileInfo(target);
                if (!info.Exists || info.Length != bytes.Length || !File.ReadAllBytes(target).AsSpan().SequenceEqual(bytes))
                {
                    Directory.CreateDirectory(Path.GetDirectoryName(target)!);
                    File.WriteAllBytes(target, bytes);
                }
                extracted.Add(entry.FullName);
            }
            catch (Exception ex) when (ex is IOException or UnauthorizedAccessException or InvalidDataException)
            {
                errors.Add($"{entry.FullName}: {ex.Message}");
            }
        }
    }

    /// <summary>"Items/&lt;rel&gt;" entry that exists as &lt;itemsDir&gt;/&lt;rel&gt;</summary>
    public static bool ExistsInItems(string zipName, string itemsDir)
    {
        const string prefix = "Items/";
        if (string.IsNullOrEmpty(itemsDir) || !zipName.StartsWith(prefix, StringComparison.OrdinalIgnoreCase))
            return false;
        return File.Exists(Path.Combine(itemsDir, zipName[prefix.Length..]));
    }
}
