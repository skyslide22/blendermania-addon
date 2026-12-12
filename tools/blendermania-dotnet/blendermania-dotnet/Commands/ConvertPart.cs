using TM_GenericMapping.Items.FbxGbxConversion;
using TM_GenericMapping.Items.FbxGbxConversion.Serialization;
using TM_GenericMapping.Items.MeshCompilation;
using TM_GenericMapping.Messaging;

namespace blendermania_dotnet;

public class ConvertPartPayload
{
    /// <summary>Required. The part's fbx; its item config json sits next to it (same name, .json).</summary>
    public string FbxPath { get; set; } = "";

    /// <summary>Required.</summary>
    public string MaterialLibraryPath { get; set; } = "";

    /// <summary>Required. Folder the part files are written to (Items/_Shared).</summary>
    public string OutputDirectory { get; set; } = "";

    /// <summary>Required. File name stem: "&lt;PartName&gt;.Mesh.Gbx", "&lt;PartName&gt;.Shape.Gbx", ...</summary>
    public string PartName { get; set; } = "";
}

/// <summary>
/// Shared part (Plans/SharedParts_Plan.md): converts one part collection into its own Gbx files. On success stdout is a
/// json array [{"Path": absolute path, "Class": node class}], which the item config lists as the collection's PartFiles.
/// </summary>
public class ConvertPart
{
    public const string COMMAND_NAME = "convert-part";

    const string JSON_CONFIG_POSTFIX = ".json";

    public static async Task<int> Execute(string payload)
    {
        ConvertPartPayload p;
        try
        {
            p = JsonSerializer.Deserialize<ConvertPartPayload>(payload)!;
        }
        catch (Exception ex)
        {
            Console.WriteLine(ex.ToString());
            return (int)ExitCodes.InvalidPayload;
        }

        try
        {
            using var fbxStream = File.OpenRead(p.FbxPath);
            using var configStream = File.OpenRead(p.FbxPath.Replace(".fbx", JSON_CONFIG_POSTFIX));
            using var materialLibraryStream = File.OpenRead(p.MaterialLibraryPath);
            var materialLibrary = DMaterialLibraryParser.Parse(materialLibraryStream);
            using var input = FbxGbxConversionInput.CreateFromItemConfig(configStream, fbxStream, materialLibrary);

            var result = new FbxGbxConverter().ConvertPart(input, p.OutputDirectory, p.PartName);
            if (result.IsFailure)
            {
                Console.WriteLine($"Error: {ConvertFbxToGbx.FormatFailure(result)}");
                return (int)ExitCodes.GBXError;
            }

            Console.WriteLine(JsonSerializer.Serialize(result.Value.Files));
            return await Task.FromResult((int)ExitCodes.Success);
        }
        catch (Exception ex)
        {
            Console.WriteLine(ex.ToString());
            return (int)ExitCodes.UnknownError;
        }
    }
}
