using GBX.NET;
using GBX.NET.Engines.GameData;
using System.Text.Json;
using TM_GenericMapping.Items.FbxGbxConversion;
using TM_GenericMapping.Items.FbxGbxConversion.Serialization;
using TM_GenericMapping.Messaging;

namespace blendermania_dotnet;

public class ConvertGbxToGltfPayload
{
    /// <summary>Required. *.Item.Gbx to convert.</summary>
    public string GbxPath { get; set; } = "";

    /// <summary>Required. MaterialLib.txt used to map material links back to library names.</summary>
    public string MaterialLibraryPath { get; set; } = "";

    /// <summary>Required. Where the scene (.glb) is written.</summary>
    public string GlbOutputPath { get; set; } = "";

    /// <summary>Required. Where the ItemConfig (.json) is written.</summary>
    public string ConfigOutputPath { get; set; } = "";

    /// <summary>Optional. Folder (inside Items) where sounds embedded in the item's particle fx are written as their
    /// own .Sound.Gbx (&lt;folder&gt;/&lt;item name&gt;/), so the config can reference them as Sound assets.</summary>
    public string? ExtractDirectory { get; set; }
}

/// <summary>
/// Item.Gbx -> .glb + ItemConfig .json (GbxFbxConverter), what Blendermania's Import panel reads.
/// Everything the converter could not convert is printed as "WARNING: ..." lines.
/// </summary>
public class ConvertGbxToGltf : ICommand
{
    public const string COMMAND_NAME = "convert-gbx-to-gltf";

    public static Task<int> Execute(string payload)
    {
        ConvertGbxToGltfPayload input;
        try
        {
            input = JsonSerializer.Deserialize<ConvertGbxToGltfPayload>(payload)!;
        }
        catch (Exception ex)
        {
            Console.WriteLine(ex.Message);
            return Task.FromResult((int)ExitCodes.InvalidPayload);
        }
        if (!File.Exists(input.GbxPath))
        {
            Console.WriteLine($"File not found: {input.GbxPath}");
            return Task.FromResult((int)ExitCodes.InvalidPayload);
        }
        if (!File.Exists(input.MaterialLibraryPath))
        {
            Console.WriteLine($"Material library not found: {input.MaterialLibraryPath}");
            return Task.FromResult((int)ExitCodes.InvalidPayload);
        }

        CGameItemModel? item;
        try
        {
            item = Gbx.ParseNode<CGameItemModel>(input.GbxPath);
        }
        catch (Exception ex)
        {
            // files extracted from the game packs have their header user data stripped (the pak keeps it separately)
            // but still carry its original size -> retry with the size patched to 0
            item = TryParseStrippedHeader(input.GbxPath);
            if (item is null)
            {
                Console.WriteLine($"Cannot read {input.GbxPath}: {ex.Message}");
                return Task.FromResult((int)ExitCodes.GBXError);
            }
            Console.WriteLine("WARNING: header user data missing (file extracted from a game pack), read without it");
        }
        if (item is null)
        {
            Console.WriteLine($"{input.GbxPath} is not an item");
            return Task.FromResult((int)ExitCodes.GBXError);
        }

        DMaterialLibrary materialLibrary;
        using (var materialLibraryStream = File.OpenRead(input.MaterialLibraryPath))
            materialLibrary = DMaterialLibraryParser.Parse(materialLibraryStream);

        var result = new GbxFbxConverter(materialLibrary) { ExtractDirectory = input.ExtractDirectory }.Convert(item, input.GbxPath);
        if (result.IsFailure)
        {
            string detail = result.Data switch
            {
                string text when !string.IsNullOrWhiteSpace(text) => ": " + text,
                Exception ex => ": " + ex.Message,
                _ => "",
            };
            Console.WriteLine($"Conversion failed: {result.ErrorCode}{detail}");
            return Task.FromResult((int)ExitCodes.GBXError);
        }

        foreach (var path in new[] { input.GlbOutputPath, input.ConfigOutputPath })
        {
            var dir = Path.GetDirectoryName(Path.GetFullPath(path));
            if (!string.IsNullOrEmpty(dir))
                Directory.CreateDirectory(dir);
        }
        GbxFbxConverter.Save(result.Value, input.GlbOutputPath, input.ConfigOutputPath);

        foreach (var warning in result.Value.Warnings)
            Console.WriteLine("WARNING: " + warning);
        Console.WriteLine($"SUCCESS: {input.GbxPath} -> {input.GlbOutputPath}");
        return Task.FromResult((int)ExitCodes.Success);
    }

    /// <summary>
    /// Item extracted from a game pack: the header user data was stripped, its size field (offset 13, Gbx v6) was
    /// kept, so GBX.NET reads the reference table/body as user data and fails. Parses the file through a stream that
    /// reports the size as 0. It is a FileStream on the real path, so GBX.NET keeps the file path and external nodes
    /// (e.g. the VegetTreeModel) resolve relative to the item.
    /// </summary>
    static CGameItemModel? TryParseStrippedHeader(string path)
    {
        try
        {
            var head = new byte[17];
            using (var probe = File.OpenRead(path))
                if (probe.Read(head, 0, head.Length) != head.Length)
                    return null;
            if (head[0] != 'G' || head[1] != 'B' || head[2] != 'X' || BitConverter.ToInt16(head, 3) < 6)
                return null;
            int userDataSize = BitConverter.ToInt32(head, PatchedHeaderStream.SizeOffset);
            if (userDataSize <= 0 || PatchedHeaderStream.SizeOffset + 4 + userDataSize <= new FileInfo(path).Length)
                return null;                                         // not the stripped case
            using var stream = new PatchedHeaderStream(path);
            return Gbx.ParseNode<CGameItemModel>(stream);
        }
        catch (Exception ex)
        {
            Console.WriteLine($"Reading without header user data failed: {ex.Message}");
            return null;
        }
    }

    /// <summary>read-only FileStream that returns 0 for the header user data size (bytes 13..16)</summary>
    sealed class PatchedHeaderStream(string path) : FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read)
    {
        public const int SizeOffset = 13;

        // only the base array read is used: FileStream's span read calls back into the array overload for subclasses
        public override int Read(byte[] buffer, int offset, int count)
        {
            long start = Position;
            int n = base.Read(buffer, offset, count);
            for (long i = Math.Max(start, SizeOffset); i < Math.Min(start + n, SizeOffset + 4); i++)
                buffer[offset + (int)(i - start)] = 0;
            return n;
        }

        public override int Read(Span<byte> buffer)
        {
            var tmp = new byte[buffer.Length];
            int n = Read(tmp, 0, tmp.Length);
            tmp.AsSpan(0, n).CopyTo(buffer);
            return n;
        }

        public override int ReadByte()
        {
            long pos = Position;
            int b = base.ReadByte();
            return b >= 0 && pos >= SizeOffset && pos < SizeOffset + 4 ? 0 : b;
        }

        public override Task<int> ReadAsync(byte[] buffer, int offset, int count, CancellationToken cancellationToken)
            => Task.FromResult(Read(buffer, offset, count));

        public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken cancellationToken = default)
            => ValueTask.FromResult(Read(buffer.Span));
    }
}
