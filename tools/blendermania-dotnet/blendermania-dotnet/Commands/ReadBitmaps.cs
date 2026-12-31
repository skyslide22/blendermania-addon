using System.Text.Json;

public class ReadBitmapsPayload
{
    /// <summary>*.Texture.Gbx files.</summary>
    public List<string> Files { get; set; } = [];
    /// <summary>Where the result json is written.</summary>
    public string OutputPath { get; set; } = "";
}

/// <summary>
/// Reads *.Texture.Gbx files back into the settings of a Bitmap asset (inverse of convert-asset Bitmap), for restoring
/// the bitmaps of imported items. Output: list of PakBitmap in the order of Files, with absolute paths.
/// </summary>
public class ReadBitmaps : ICommand
{
    public const string COMMAND_NAME = "read-bitmaps";

    public static Task<int> Execute(string payload)
    {
        ReadBitmapsPayload input;
        try
        {
            var json = File.Exists(payload) ? File.ReadAllText(payload) : payload;
            input = JsonSerializer.Deserialize<ReadBitmapsPayload>(json)!;
        }
        catch (Exception ex)
        {
            Console.WriteLine(ex.Message);
            return Task.FromResult((int)ExitCodes.InvalidPayload);
        }

        var bitmaps = input.Files.Select(ReadPakAssets.ReadBitmap).ToList();
        File.WriteAllText(input.OutputPath, JsonSerializer.Serialize(bitmaps, ReadPakAssets.OutputOptions));
        Console.WriteLine($"SUCCESS: {bitmaps.Count} bitmaps -> {input.OutputPath}");
        return Task.FromResult((int)ExitCodes.Success);
    }
}
