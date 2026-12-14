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

/// <summary>Placements Blendermania wrote into the map. Map items matching an entry exactly (model + position + rotation +
/// pivot bits) are owned by Blendermania.
/// Stored as a sidecar file &lt;ManifestDir&gt;/&lt;id&gt;.json; the map only holds the id (trait Blendermania_ManifestId).
/// A big manifest in the map metadata hits the ManiaScript storage limit ("Persistent storage limit reached" in
/// editor plugins reading map metadata). Every write gets a new id, so copies of a map keep their own manifest.
/// Older exports stored the whole manifest in the trait Blendermania_Manifest: still read, removed on the next write.</summary>
public class MapManifest
{
    public const string TraitName = "Blendermania_Manifest";        // old: full json in the map
    public const string IdTraitName = "Blendermania_ManifestId";

    public int Format { get; set; } = 1;
    public Dictionary<string, string> Info { get; set; } = new();
    public List<MapManifestEntry> Placements { get; set; } = [];
    public List<string> Embedded { get; set; } = [];

    /// <summary>where the manifest came from: "file", "metadata" (old export), "missing" (id in the map, file not
    /// found: exported on another computer or deleted), "none"</summary>
    public static MapManifest? Read(CGameCtnChallenge map, string manifestDir, out string status)
    {
        var id = map.ScriptMetadata?.GetText(IdTraitName);
        if (!string.IsNullOrEmpty(id))
        {
            var path = FilePath(manifestDir, id);
            if (path != null && File.Exists(path))
            {
                try
                {
                    var stored = JsonSerializer.Deserialize<StoredManifest>(File.ReadAllText(path), Constants.CommonJsonSerializerOptions);
                    if (stored != null)
                    {
                        status = "file";
                        return stored.Expand();
                    }
                }
                catch (Exception ex) when (ex is JsonException or FormatException or IOException or IndexOutOfRangeException) { }
            }
            status = "missing";
            return null;
        }
        var text = map.ScriptMetadata?.GetText(TraitName);
        if (!string.IsNullOrEmpty(text))
        {
            try
            {
                var old = JsonSerializer.Deserialize<MapManifest>(text, Constants.CommonJsonSerializerOptions);
                status = old != null ? "metadata" : "none";
                return old;
            }
            catch (JsonException) { }
        }
        status = "none";
        return null;
    }

    /// <summary>manifest -> new sidecar file, the map gets its id (the old in-map manifest is removed)</summary>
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
        map.ScriptMetadata.Remove(TraitName);
        map.ScriptMetadata.Declare(IdTraitName, id);
    }

    static string? FilePath(string dir, string id)
    {
        if (string.IsNullOrEmpty(dir) || id.Length > 64 || id.Any(c => !char.IsAsciiLetterOrDigit(c)))
            return null;
        return Path.Combine(dir, id + ".json");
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
