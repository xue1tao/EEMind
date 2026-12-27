using System;
using System.Diagnostics;
using System.IO;
using System.Text;

internal static class Launcher
{
    // Quote for the Windows CRT argv parser, including terminal backslashes.
    private static string Quote(string value)
    {
        var text = new StringBuilder("\"");
        int slashes = 0;
        foreach (char c in value)
        {
            if (c == '\\') { slashes++; continue; }
            if (c == '"') text.Append('\\', slashes + 1);
            text.Append('\\', slashes).Append(c);
            slashes = 0;
        }
        return text.Append('\\', slashes * 2).Append('"').ToString();
    }

    public static int Main(string[] args)
    {
        int result = 1;
        try
        {
            string root = AppDomain.CurrentDomain.BaseDirectory;
            string python = Path.Combine(root, "runtime", "python.exe");
            var command = new StringBuilder("-B -X utf8 -m eemind");
            if (args.Length == 0) command.Append(" ui");
            foreach (string arg in args) command.Append(" ").Append(Quote(arg));
            var info = new ProcessStartInfo(python, command.ToString());
            info.UseShellExecute = false;
            info.EnvironmentVariables["EEMIND_PACKAGED"] = "1";
            // Python receives the same console event and drains active requests.
            using (var child = Process.Start(info))
            {
                Console.CancelKeyPress += delegate(object sender, ConsoleCancelEventArgs e) {
                    e.Cancel = true;
                };
                child.WaitForExit();
                result = child.ExitCode;
            }
        }
        catch (Exception exc)
        {
            Console.Error.WriteLine("EEMind 启动失败，请完整解压程序包。 " + exc.Message);
        }
        if (result != 0 && args.Length == 0 && !Console.IsInputRedirected)
        {
            Console.Error.WriteLine("按回车退出。");
            Console.ReadLine();
        }
        return result;
    }
}
