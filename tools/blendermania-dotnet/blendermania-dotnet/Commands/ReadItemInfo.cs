using TM_GenericMapping.Messaging;
using NVec3 = System.Numerics.Vector3;
using Matrix4x4 = System.Numerics.Matrix4x4;
using System.Text.Json;
using GBX.NET;
using GBX.NET.Engines.GameData;
using TM_GenericMapping.Items;
using TM_GenericMapping.Items.MeshCompilation;

namespace blendermania_dotnet;

public class ReadItemInfoEntry
{
    /// <summary>Required. *.Item.Gbx</summary>
    public string Path { get; set; } = "";
    /// <summary>Where the icon is written (.webp), empty: no icon.</summary>
    public string IconPath { get; set; } = "";
}

public class ReadItemInfoPayload
{
    public List<ReadItemInfoEntry> Items { get; set; } = [];
    /// <summary>Json output file, empty: printed to stdout.</summary>
    public string OutputPath { get; set; } = "";
}

/// <summary>
/// Info about Item.Gbx files for Blendermania's map placeholders: name, author, waypoint type, bounding box of the
/// visible meshes in item space (TM axes, Y up; the first variant / lowest LOD only) and the icon as .webp.
/// One item that can not be read does not stop the others: its entry carries an Error.
/// </summary>
public class ReadItemInfo : ICommand
{
    public const string COMMAND_NAME = "read-item-info";

    public static Task<int> Execute(string payload)
    {
        var json = File.Exists(payload) ? File.ReadAllText(payload) : payload;
        var input = JsonSerializer.Deserialize<ReadItemInfoPayload>(json, Constants.CommonJsonSerializerOptions)
            ?? throw new Exception("Invalid json");

        var results = new List<object>();
        foreach (var entry in input.Items)
        {
            try
            {
                results.Add(Read(entry));
            }
            catch (Exception ex)
            {
                results.Add(new { entry.Path, Error = ex.Message });
            }
        }

        var text = JsonSerializer.Serialize(new { Items = results });
        if (string.IsNullOrEmpty(input.OutputPath))
            Console.WriteLine(text);
        else
            File.WriteAllText(input.OutputPath, text);
        return Task.FromResult((int)ExitCodes.Success);
    }

    static object Read(ReadItemInfoEntry entry)
    {
        var item = Gbx.ParseNode<CGameItemModel>(entry.Path) ?? throw new Exception("not an item");
        var warnings = new List<string>();

        float[]? min = null, max = null;
        string waypoint = item.WaypointType.ToString();
        var kinds = new HashSet<string>();
        var parsed = new ItemParser().Parse(item);
        if (parsed.IsSuccess)
        {
            var normalized = parsed.Value;
            waypoint = normalized.WaypointType.ToString();
            CollectKinds(normalized, normalized.Model, kinds, 0);
            if (normalized.LightPool.Count > 0)
                kinds.Add("Light");
            var box = new Box();
            AddModel(normalized, normalized.Model, Matrix4x4.Identity, box, meshes: true, depth: 0);
            if (!box.Valid)
                AddModel(normalized, normalized.Model, Matrix4x4.Identity, box, meshes: false, depth: 0);   // collision only
            if (box.Valid)
            {
                min = [box.Min.X, box.Min.Y, box.Min.Z];
                max = [box.Max.X, box.Max.Y, box.Max.Z];
            }
        }
        else
        {
            warnings.Add($"geometry not read: {parsed.ErrorCode}");
        }

        string iconPath = "";
        if (!string.IsNullOrEmpty(entry.IconPath))
        {
            var webP = item.IconWebP;
            if (webP is not { Length: > 0 } && item.Icon is { } icon)
                webP = IconCodec.EncodeWebP(icon);
            if (webP is { Length: > 0 })
            {
                var dir = System.IO.Path.GetDirectoryName(System.IO.Path.GetFullPath(entry.IconPath));
                if (!string.IsNullOrEmpty(dir))
                    Directory.CreateDirectory(dir);
                File.WriteAllBytes(entry.IconPath, webP);
                iconPath = entry.IconPath;
            }
        }

        var mark = ItemMark.Read(item);

        return new
        {
            entry.Path,
            Name = item.Ident.Id,
            item.Ident.Author,
            WaypointType = waypoint,
            Kinds = kinds.OrderBy(k => k).ToList(),   // Tree, Light, Fx, Dynamic, Trigger (placeholder style choice)
            Min = min,
            Max = max,
            IconPath = iconPath,
            // open mark of items built with TM_CSharpMapping, null = none found (ItemMark)
            Mark = mark is null ? null : new { mark.ConverterVersion, mark.Generator, mark.FoundIn, mark.Text },
            Warnings = warnings,
        };
    }

    sealed class Box
    {
        public NVec3 Min = new(float.MaxValue);
        public NVec3 Max = new(float.MinValue);
        public bool Valid => Min.X <= Max.X;

        public void Add(NVec3 p)
        {
            Min = NVec3.Min(Min, p);
            Max = NVec3.Max(Max, p);
        }
    }

    static void AddModel(NormalizedItem item, NormalizedModel? model, Matrix4x4 transform, Box box, bool meshes, int depth)
    {
        if (model is null || depth > 32)
            return;
        if (meshes)
        {
            foreach (var mesh in model.Meshes)
            {
                if ((mesh.LODMask & 1) == 0 || !item.MeshPool.TryGetValue(mesh.MeshKey, out var data))
                    continue;
                foreach (var p in data.Positions)
                    box.Add(NVec3.Transform(new NVec3(p.X, p.Y, p.Z), transform));
            }
        }
        else
        {
            foreach (var shape in model.Shapes)
            {
                if (!item.ShapePool.TryGetValue(shape.ShapeKey, out var data))
                    continue;
                foreach (var p in data.Positions)
                    box.Add(NVec3.Transform(new NVec3(p.X, p.Y, p.Z), transform));
            }
        }
        foreach (var child in model.Children)
        {
            var local = Matrix4x4.CreateFromQuaternion(child.Rotation) * Matrix4x4.CreateTranslation(child.Position);
            AddModel(item, Pool(item, child.ModelKey), local * transform, box, meshes, depth + 1);
        }
        if (model.Variants.Count > 0)
            AddModel(item, Pool(item, model.Variants[0].ModelKey), transform, box, meshes, depth + 1);
    }

    static void CollectKinds(NormalizedItem item, NormalizedModel? model, HashSet<string> kinds, int depth)
    {
        if (model is null || depth > 32)
            return;
        switch (model.Type)
        {
            case ModelType.VegetTreeModel: kinds.Add("Tree"); break;
            case ModelType.ParticleFx: kinds.Add("Fx"); break;
            case ModelType.Dynamic: kinds.Add("Dynamic"); break;
            case ModelType.Trigger_Special: kinds.Add("Trigger"); break;
        }
        if (model.Lights.Count > 0)
            kinds.Add("Light");
        foreach (var child in model.Children)
            CollectKinds(item, Pool(item, child.ModelKey), kinds, depth + 1);
        if (model.Variants.Count > 0)
            CollectKinds(item, Pool(item, model.Variants[0].ModelKey), kinds, depth + 1);
    }

    static NormalizedModel? Pool(NormalizedItem item, int key) => item.ModelPool.TryGetValue(key, out var m) ? m : null;
}
