Option Explicit

Dim shell, command, argument
If WScript.Arguments.Count = 0 Then
    WScript.Echo "Specificare il programma da avviare e i suoi argomenti."
    WScript.Quit 2
End If

command = ""
For Each argument In WScript.Arguments
    If InStr(argument, """") > 0 Then
        WScript.Echo "Gli argomenti non possono contenere virgolette."
        WScript.Quit 2
    End If
    If Len(command) > 0 Then command = command & " "
    command = command & """" & argument & """"
Next

Set shell = CreateObject("Wscript.Shell")
WScript.Quit shell.Run(command, 0, True)
