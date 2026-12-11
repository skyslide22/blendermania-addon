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

/// <summary>Trigger cells of a MediaTracker in-game clip (x, z: 1/3 block; y: block coord).</summary>
public class MapClipTriggerIn
{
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

/// <summary>Placements Blendermania wrote into the map, stored in the map metadata (trait Blendermania_Manifest).
/// Map items matching an entry exactly (model + position + rotation + pivot bits) are owned by Blendermania.</summary>
public class MapManifest
{
    public const string TraitName = "Blendermania_Manifest";

    public int Format { get; set; } = 1;
    public Dictionary<string, string> Info { get; set; } = new();
    public List<MapManifestEntry> Placements { get; set; } = [];
    public List<string> Embedded { get; set; } = [];

    public static MapManifest? Read(CGameCtnChallenge map)
    {
        var text = map.ScriptMetadata?.GetText(TraitName);
        if (string.IsNullOrEmpty(text))
            return null;
        try { return JsonSerializer.Deserialize<MapManifest>(text, Constants.CommonJsonSerializerOptions); }
        catch (JsonException) { return null; }
    }

    public void Write(CGameCtnChallenge map)
    {
        map.ScriptMetadata ??= new GBX.NET.Engines.Script.CScriptTraitsMetadata();
        map.ScriptMetadata.Declare(TraitName, JsonSerializer.Serialize(this));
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
