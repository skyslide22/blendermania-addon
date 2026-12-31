using GBX.NET;
using GBX.NET.LZO;
using GBX.NET.Engines.Game;
using blendermania_dotnet;
using System.Text.Json;
using GBX.NET.Exceptions;
using System.Diagnostics.CodeAnalysis;

// run to debug:
// dotnet run -- <command> <jsonpayloadpath>

// run to publish:
// dotnet publish -r win-x64 -p:PublishSingleFile=true --self-contained true -c Release

// run to start
// blendermania-dotnet.exe <command> <jsonpayloadpath>

// PAYLOAD example for "place-objects-on-map"
/*
{
    "Path": "C:/Users/Vladimir/Documents/Trackmania/Maps/Debuger/TestMap.Map.Gbx",
    "Items": [
        {
            "Name": "TestItem.Item.Gbx",
            "Path": "C:/Users/Vladimir/Documents/Trackmania/Items/TestItem.Item.Gbx",
            "Position": {"X": 0,"Y": 0,"Z": 0},
            "Rotation": {"X": 0,"Y": 0,"Z": 0},
            "Pivot": {"X": 0,"Y": 0,"Z": 0}
        }
    ]
}
*/



Gbx.LZO = new Lzo();

try
{
    var command = args.ElementAtOrDefault(0);
    if (string.IsNullOrEmpty(command))
    {
        Console.WriteLine("Command is not provided");
        return (int)ExitCodes.InvalidPayload;
    }

    // bug reports: which converter build is installed (no payload)
    if (command == "version")
    {
        static string Ver(Type t) =>
            t.Assembly.GetCustomAttributes(typeof(System.Reflection.AssemblyInformationalVersionAttribute), false)
                .OfType<System.Reflection.AssemblyInformationalVersionAttribute>().FirstOrDefault()?.InformationalVersion
            ?? t.Assembly.GetName().Version?.ToString() ?? "?";
        Console.WriteLine(JsonSerializer.Serialize(new Dictionary<string, string>
        {
            ["Tool"] = Ver(typeof(ExitCodes)),
            ["TM_CSharpMapping"] = Ver(typeof(TM_GenericMapping.Items.FbxGbxConversion.FbxGbxConversionInput)),
            ["GBX.NET"] = Ver(typeof(Gbx)),
            ["Runtime"] = System.Runtime.InteropServices.RuntimeInformation.FrameworkDescription,
        }));
        return 0;
    }

    var payload = args.ElementAtOrDefault(1);
    if (string.IsNullOrEmpty(payload))
    {
        Console.WriteLine("Payload path is not provided");
        return (int)ExitCodes.InvalidPayload;
    }




    switch (command)
    {
        case PlaceObjectsOnMap.COMMAND_NAME:
            return await PlaceObjectsOnMap.Execute(payload);
        case ConvertFbxToGbx.COMMAND_NAME:
            return await ConvertFbxToGbx.Execute(payload);
        case ConvertFbxToGbx.PLANNING_COMMAND_NAME:
            return await ConvertFbxToGbx.ExecutePlanning(payload);
        case ConvertServer.COMMAND_NAME:   // payload unused ("-"), requests come from stdin
            return await ConvertServer.Execute(payload);
        case ConvertPart.COMMAND_NAME:
            return await ConvertPart.Execute(payload);
        case ConvertAsset.COMMAND_NAME:
            return await ConvertAsset.Execute(payload);
        case ConvertFxToJson.COMMAND_NAME:
            return await ConvertFxToJson.Execute(payload);
        case ConvertAssetsBatch.COMMAND_NAME:
            return await ConvertAssetsBatch.Execute(payload);
        case ReadBitmaps.COMMAND_NAME:
            return await ReadBitmaps.Execute(payload);
        case ReadPakAssets.COMMAND_NAME:
            return await ReadPakAssets.Execute(payload);
        case ConvertGbxToGltf.COMMAND_NAME:
            return await ConvertGbxToGltf.Execute(payload);
        case SyncMap.COMMAND_NAME:
            return await SyncMap.Execute(payload);
        case ReadItemInfo.COMMAND_NAME:
            return await ReadItemInfo.Execute(payload);
        case ReadMap.COMMAND_NAME:
            return await ReadMap.Execute(payload);

        default:
            throw new Exception("No such command: " + command);
    }
}


catch (Exception err)
{
    Console.WriteLine("Error: " + err.Message); if (Environment.GetEnvironmentVariable("BLENDERMANIA_DOTNET_TRACE") == "1") Console.WriteLine(err);
    return (int)ExitCodes.UnknownError;

}