using System.Text;
using System.Text.Json;

namespace blendermania_dotnet;

public class ConvertServerResponse
{
    public int ExitCode { get; set; }

    /// <summary>What the one-shot command prints (console output of the conversion).</summary>
    public string Output { get; set; } = "";
}

/// <summary>
/// Converts many items in one process: reads one ConvertFbxToGbxPayload (json) per line from stdin, answers each with
/// one ConvertServerResponse line on stdout and ends with stdin. Most of a single convert is process start and JIT
/// (~1.4 s of ~1.5 s), so item exports keep a few of these running instead of starting one process per item.
/// </summary>
public class ConvertServer : ICommand
{
    public const string COMMAND_NAME = "convert-server";

    public static async Task<int> Execute(string payload)
    {
        var utf8 = new UTF8Encoding(encoderShouldEmitUTF8Identifier: false);
        using var requests = new StreamReader(Console.OpenStandardInput(), utf8);
        using var responses = new StreamWriter(Console.OpenStandardOutput(), utf8) { AutoFlush = true };

        while (await requests.ReadLineAsync() is { } line)
        {
            if (string.IsNullOrWhiteSpace(line))
                continue;

            // the converter prints to the console: that belongs into the response of this item
            var output = new StringWriter();
            Console.SetOut(output);
            Console.SetError(output);

            int exitCode = await ConvertFbxToGbx.Execute(line);   // catches its exceptions
            await responses.WriteLineAsync(JsonSerializer.Serialize(
                new ConvertServerResponse { ExitCode = exitCode, Output = output.ToString() }));
        }
        return (int)ExitCodes.Success;
    }
}
