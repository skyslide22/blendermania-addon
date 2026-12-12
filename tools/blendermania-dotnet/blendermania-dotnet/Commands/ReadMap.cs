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
        if (map.EmbeddedZipData is { Length: > 0 })
        {
            using var zip = map.OpenReadEmbeddedZipData();
            embedded.AddRange(zip.Entries.Select(e => e.FullName));
        }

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
            // MediaTracker in-game clips with their trigger cells (1/3 block in x and z)
            Clips = (map.ClipGroupInGame?.Clips ?? []).Select(c => new
            {
                Name = c.Clip?.Name ?? "",
                Coords = (c.Trigger.Coords ?? []).Select(v => new[] { v.X, v.Y, v.Z }).ToList(),
                Condition = c.Trigger.Condition.ToString(),
                c.Trigger.ConditionValue,
            }).ToList(),
            Manifest = map.ScriptMetadata?.GetText(MapManifest.TraitName),
            Embedded = embedded,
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
}
