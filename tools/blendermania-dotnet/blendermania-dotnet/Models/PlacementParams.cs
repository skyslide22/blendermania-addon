using GBX.NET;
using GBX.NET.Engines.Game;
using GBX.NET.Engines.GameData;

namespace blendermania_dotnet;

/// <summary>Placement options of an anchored object, keys = Blendermania utils/maps/params.py PLACEMENT_PARAMS.
/// New option: one Apply line + one Read entry. Values are strings (enums by name, numbers invariant).</summary>
public static class PlacementParams
{
    public static void Apply(CGameCtnAnchoredObject o, Dictionary<string, string>? values)
    {
        if (values is null) return;
        string Get(string key) => values.TryGetValue(key, out var v) ? v ?? "" : "";
        foreach (var (key, value) in values)
        {
            switch (key)
            {
                case "Color": o.Color = Enum.Parse<DifficultyColor>(value, true); break;
                case "AnimPhaseOffset": o.AnimPhaseOffset = Enum.Parse<CGameCtnAnchoredObject.EPhaseOffset>(value, true); break;
                case "LightmapQuality": o.LightmapQuality = Enum.Parse<LightmapQuality>(value, true); break;
                case "Skin": o.PackDesc = Pack(value, Get("SkinUrl")); break;
                case "ForegroundSkin": o.ForegroundPackDesc = Pack(value, Get("ForegroundSkinUrl")); break;
                case "SkinUrl": case "ForegroundSkinUrl": break;           // with Skin / ForegroundSkin
                case "WaypointTag": case "WaypointOrder": break;           // below
                default: Console.WriteLine($"WARNING: unknown placement option {key}"); break;
            }
        }
        var tag = Get("WaypointTag");
        if (tag.Length > 0)
        {
            var w = o.WaypointSpecialProperty ??= NewWaypoint();
            w.Tag = tag;
            w.Order = int.TryParse(Get("WaypointOrder"), out var order) ? order : 0;
        }
    }

    static PackDesc? Pack(string path, string url)
        => path.Length == 0 && url.Length == 0 ? null : new PackDesc(path, null, url.Length == 0 ? null : url);

    static CGameWaypointSpecialProperty NewWaypoint()
    {
        var w = new CGameWaypointSpecialProperty();
        w.CreateChunk<CGameWaypointSpecialProperty.Chunk2E009000>().Version = 2;
        return w;
    }

    public static Dictionary<string, string> Read(CGameCtnAnchoredObject o) => new()
    {
        ["Color"] = o.Color.ToString(),
        ["AnimPhaseOffset"] = o.AnimPhaseOffset.ToString(),
        ["LightmapQuality"] = o.LightmapQuality.ToString(),
        ["Skin"] = o.PackDesc?.FilePath ?? "",
        ["SkinUrl"] = o.PackDesc?.LocatorUrl ?? "",
        ["ForegroundSkin"] = o.ForegroundPackDesc?.FilePath ?? "",
        ["ForegroundSkinUrl"] = o.ForegroundPackDesc?.LocatorUrl ?? "",
        ["WaypointTag"] = o.WaypointSpecialProperty?.Tag ?? "",
        ["WaypointOrder"] = (o.WaypointSpecialProperty?.Order ?? 0).ToString(),
    };
}
