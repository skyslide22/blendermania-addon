using System.Globalization;
using System.Text.Json;
using GBX.NET;
using GBX.NET.Engines.Game;

namespace blendermania_dotnet;

public class MapModelRef
{
    /// <summary>Item id: path below Items with backslashes (custom) or the vanilla name.</summary>
    public string Id { get; set; } = "";
    public string Author { get; set; } = "";
}

/// <summary>MediaTracker clip groups with trigger cells (Intro / Podium / Ambiance are single clips without triggers).</summary>
public static class MapClipGroups
{
    public const string InGame = "InGame";
    public const string EndRace = "EndRace";

    public static IEnumerable<(string Name, CGameCtnMediaClipGroup Group)> All(CGameCtnChallenge map)
    {
        if (map.ClipGroupInGame is { } inGame) yield return (InGame, inGame);
        if (map.ClipGroupEndRace is { } endRace) yield return (EndRace, endRace);
    }

    public static CGameCtnMediaClipGroup? Get(CGameCtnChallenge map, string name) => name switch
    {
        EndRace => map.ClipGroupEndRace,
        _ => map.ClipGroupInGame,
    };
}

/// <summary>Trigger cells of a MediaTracker clip (x, z: 1/3 block; y: block coord).</summary>
public class MapClipTriggerIn
{
    /// <summary>Clip group: InGame (default) or EndRace (MapClipGroups).</summary>
    public string Group { get; set; } = MapClipGroups.InGame;
    public string Name { get; set; } = "";
    public List<int[]> Coords { get; set; } = [];
}

public class MapPlacementIn
{
    public string Uid { get; set; } = "";
    public MapModelRef Model { get; set; } = new();
    public float[] Position { get; set; } = [0, 0, 0];
    public float[] YawPitchRoll { get; set; } = [0, 0, 0];
    public float[] Pivot { get; set; } = [0, 0, 0];
    public Dictionary<string, string>? Params { get; set; }
    /// <summary>Key (MapPlacementKey) of a map item this placement takes over: an item placed in the game editor that
    /// was imported into Blender as an own placement. That item is removed like the items of the previous export.</summary>
    public string? Replaces { get; set; }
}

/// <summary>Who exports: a map collection of a .blend. Several .blends (also on different computers) can export into one
/// map, each only replaces its own items.</summary>
public class MapExportSource
{
    /// <summary>Id of the map collection, stored in its .blend (letters and digits).</summary>
    public string Id { get; set; } = "";
    /// <summary>blend (file name), file (hash of its full path), collection. Finds the previous export when the .blend was
    /// not saved after it (id lost) and exports of older versions (without id).</summary>
    public Dictionary<string, string> Info { get; set; } = new();
    /// <summary>Uids taken over from other exports by a map import.</summary>
    public List<string> TakenUids { get; set; } = [];

    public bool Wrote(MapManifest m)
    {
        string Of(Dictionary<string, string> info, string name) => info.GetValueOrDefault(name) ?? "";
        if (Of(Info, "blend") == "" || Of(Info, "blend") != Of(m.Info, "blend") || Of(Info, "collection") != Of(m.Info, "collection"))
            return false;
        return m.Source == "" || Of(Info, "file") == Of(m.Info, "file");
    }
}

/// <summary>Placements one .blend wrote into the map. Map items matching an entry exactly (model + position + rotation +
/// pivot bits) are owned by it.
/// Stored as a sidecar file &lt;ManifestDir&gt;/&lt;id&gt;.json; the map only holds the id, one trait per source
/// (Blendermania_Manifest_&lt;source&gt;): exports of other .blends stay valid, also those whose file is on another computer.
/// A big manifest in the map metadata hits the ManiaScript storage limit ("Persistent storage limit reached" in
/// editor plugins reading map metadata). Every write gets a new id, so copies of a map keep their own manifest.
/// Older exports had one manifest per map, still read: its id in Blendermania_ManifestId, before that the whole json in
/// Blendermania_Manifest.</summary>
public class MapManifest
{
    public const string TraitName = "Blendermania_Manifest";        // old: full json in the map
    public const string IdTraitName = "Blendermania_ManifestId";    // old: one id per map
    public const string SourceTraitPrefix = "Blendermania_Manifest_";

    public int Format { get; set; } = 1;
    public Dictionary<string, string> Info { get; set; } = new();
    public List<MapManifestEntry> Placements { get; set; } = [];
    public List<string> Embedded { get; set; } = [];

    /// <summary>source id, empty for the one manifest per map of older versions</summary>
    [System.Text.Json.Serialization.JsonIgnore]
    public string Source { get; set; } = "";
    /// <summary>trait of the map it was read from</summary>
    [System.Text.Json.Serialization.JsonIgnore]
    public string Trait { get; set; } = "";

    /// <summary>manifest -> new sidecar file, the map gets its id</summary>
    public void Write(CGameCtnChallenge map, string manifestDir)
    {
        if (string.IsNullOrEmpty(manifestDir))
            throw new Exception("sync-map: ManifestDir missing");
        Directory.CreateDirectory(manifestDir);
        var id = Guid.NewGuid().ToString("N");
        var path = FilePath(manifestDir, id)!;
        var tmp = path + ".tmp";
        File.WriteAllText(tmp, JsonSerializer.Serialize(StoredManifest.Compact(this, map.MapUid ?? "")));
        File.Move(tmp, path, true);

        map.ScriptMetadata ??= new GBX.NET.Engines.Script.CScriptTraitsMetadata();
        Remove(map);
        Trait = Source == "" ? IdTraitName : SourceTraitPrefix + Source;
        map.ScriptMetadata.Remove(Trait);
        map.ScriptMetadata.Declare(Trait, id);
    }

    /// <summary>the map forgets this manifest (the file stays, a copy of the map may use it)</summary>
    public void Remove(CGameCtnChallenge map)
    {
        if (Trait != "")
            map.ScriptMetadata?.Remove(Trait);
        Trait = "";
    }

    public static string? FilePath(string dir, string id)
    {
        if (string.IsNullOrEmpty(dir) || id.Length > 64 || id.Any(c => !char.IsAsciiLetterOrDigit(c)))
            return null;
        return Path.Combine(dir, id + ".json");
    }
}

/// <summary>All manifests of a map</summary>
public class MapManifests
{
    public List<MapManifest> Found { get; } = [];
    /// <summary>Sources whose manifest file is not here (exported on another computer or deleted), "" = older version.</summary>
    public List<string> Missing { get; } = [];

    public static MapManifests Read(CGameCtnChallenge map, string manifestDir)
    {
        var all = new MapManifests();
        if (map.ScriptMetadata is not { } metadata)
            return all;
        var traits = metadata.Traits.Keys.Where(k => k.StartsWith(MapManifest.SourceTraitPrefix, StringComparison.Ordinal))
            .Order(StringComparer.Ordinal).ToList();
        foreach (var trait in traits.Append(MapManifest.IdTraitName))
        {
            var id = metadata.GetText(trait);
            if (string.IsNullOrEmpty(id))
                continue;
            var source = trait == MapManifest.IdTraitName ? "" : trait[MapManifest.SourceTraitPrefix.Length..];
            if (ReadFile(MapManifest.FilePath(manifestDir, id)) is { } m)
            {
                (m.Source, m.Trait) = (source, trait);
                all.Found.Add(m);
            }
            else
                all.Missing.Add(source);
        }
        var text = metadata.GetText(MapManifest.TraitName);
        if (!string.IsNullOrEmpty(text) && string.IsNullOrEmpty(metadata.GetText(MapManifest.IdTraitName)))
        {
            try
            {
                if (JsonSerializer.Deserialize<MapManifest>(text, Constants.CommonJsonSerializerOptions) is { } old)
                {
                    old.Trait = MapManifest.TraitName;
                    all.Found.Add(old);
                }
            }
            catch (JsonException) { }
        }
        return all;
    }

    static MapManifest? ReadFile(string? path)
    {
        if (path == null || !File.Exists(path))
            return null;
        try
        {
            return JsonSerializer.Deserialize<StoredManifest>(File.ReadAllText(path), Constants.CommonJsonSerializerOptions)?.Expand();
        }
        catch (Exception ex) when (ex is JsonException or FormatException or IOException or IndexOutOfRangeException or ArgumentOutOfRangeException)
        {
            return null;
        }
    }

    /// <summary>the previous export of `source`, null without. By id, else written by the same .blend and collection
    /// (not when the id's own manifest is only missing here).</summary>
    public MapManifest? Of(MapExportSource source)
    {
        if (source.Id != "" && Found.Find(m => m.Source == source.Id) is { } own)
            return own;
        return source.Id != "" && Missing.Contains(source.Id) ? null : Found.Find(source.Wrote);
    }

    /// <summary>the previous export of `source` can't be found, but may be in a file that is not here</summary>
    public bool IsMissing(MapExportSource source)
        => Of(source) == null && (Missing.Contains("") || source.Id != "" && Missing.Contains(source.Id));

    /// <summary>every placement once: a uid in several manifests (merged maps) counts where the map still has its item</summary>
    public MapManifest Merged(CGameCtnChallenge map, MapExportSource source)
    {
        var inMap = (map.AnchoredObjects ?? []).Select(MapPlacementKey.Of).ToHashSet();
        var own = Of(source);
        var taken = source.TakenUids.ToHashSet();
        var merged = new MapManifest { Info = (own ?? Found.FirstOrDefault())?.Info ?? new() };
        var byUid = new Dictionary<string, int>();
        foreach (var m in Found.OrderByDescending(m => m == own))
        {
            foreach (var e in m.Placements)
            {
                e.Own = m == own || taken.Contains(e.Uid);
                if (e.Uid == "" || byUid.TryAdd(e.Uid, merged.Placements.Count))
                    merged.Placements.Add(e);
                else if (!inMap.Contains(merged.Placements[byUid[e.Uid]].Key) && inMap.Contains(e.Key))
                    merged.Placements[byUid[e.Uid]] = e;
            }
            merged.Embedded.AddRange(m.Embedded.Except(merged.Embedded, StringComparer.OrdinalIgnoreCase));
        }
        return merged;
    }
}

/// <summary>Sidecar file format: each model path once, placements as "uid;model index;hex float bits" (position,
/// yaw pitch roll, pivot; pivot left out when zero).</summary>
public class StoredManifest
{
    public int Format { get; set; } = 2;
    /// <summary>uid of the map when written (information only: the editor gives a new uid on Save As)</summary>
    public string MapUid { get; set; } = "";
    public Dictionary<string, string> Info { get; set; } = new();
    public List<string> Models { get; set; } = [];
    public List<string> Placements { get; set; } = [];
    public List<string> Embedded { get; set; } = [];

    static string Hex(float f) => BitConverter.SingleToInt32Bits(f == 0f ? 0f : f).ToString("X8");
    static float Float(string s, int at) => BitConverter.Int32BitsToSingle(int.Parse(s.AsSpan(at, 8), NumberStyles.HexNumber));

    public static StoredManifest Compact(MapManifest m, string mapUid)
    {
        var stored = new StoredManifest { MapUid = mapUid, Info = m.Info, Embedded = m.Embedded };
        var index = new Dictionary<string, int>();
        foreach (var e in m.Placements)
        {
            if (!index.TryGetValue(e.Model, out var i))
            {
                i = index[e.Model] = stored.Models.Count;
                stored.Models.Add(e.Model);
            }
            var floats = e.Pivot.All(v => v == 0f) ? e.Position.Concat(e.YawPitchRoll) : e.Position.Concat(e.YawPitchRoll).Concat(e.Pivot);
            stored.Placements.Add($"{e.Uid};{i};{string.Concat(floats.Select(Hex))}");
        }
        return stored;
    }

    public MapManifest Expand()
    {
        var m = new MapManifest { Info = Info, Embedded = Embedded };
        foreach (var row in Placements)
        {
            var parts = row.Split(';');
            var bits = parts[2];
            var f = Enumerable.Range(0, bits.Length / 8).Select(k => Float(bits, k * 8)).ToArray();
            m.Placements.Add(new MapManifestEntry
            {
                Uid = parts[0],
                Model = Models[int.Parse(parts[1], CultureInfo.InvariantCulture)],
                Position = f[0..3],
                YawPitchRoll = f[3..6],
                Pivot = f.Length >= 9 ? f[6..9] : [0, 0, 0],
            });
        }
        return m;
    }
}

public class MapManifestEntry
{
    public string Uid { get; set; } = "";
    public string Model { get; set; } = "";
    public float[] Position { get; set; } = [0, 0, 0];
    public float[] YawPitchRoll { get; set; } = [0, 0, 0];
    public float[] Pivot { get; set; } = [0, 0, 0];
    /// <summary>read-map: placed (or taken over) by the asking map collection, not by another .blend</summary>
    public bool Own { get; set; }

    [System.Text.Json.Serialization.JsonIgnore]
    public string Key => MapPlacementKey.Of(Model, Position, YawPitchRoll, Pivot);
}

public static class MapPlacementKey
{
    static string Bits(float f) => BitConverter.SingleToInt32Bits(f == 0f ? 0f : f).ToString("X8"); // -0 == 0

    public static string Of(string model, float[] pos, float[] ypr, float[] pivot)
        => string.Join("|", new[] { model.ToLowerInvariant() }
            .Concat(pos.Concat(ypr).Concat(pivot).Select(Bits)));

    public static string Of(CGameCtnAnchoredObject o)
        => Of(o.ItemModel.Id, Arr(o.AbsolutePositionInMap), Arr(o.YawPitchRoll), Arr(o.PivotPosition));

    public static float[] Arr(Vec3 v) => [v.X, v.Y, v.Z];
}
