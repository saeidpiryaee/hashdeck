' HashDeck - double-click launcher that stays out of the way.
' It starts "Start HashDeck.bat" without showing a console window.
Option Explicit

Dim shell, fso, here, bat
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
bat = here & "\Start HashDeck.bat"

If Not fso.FileExists(bat) Then
  MsgBox "Start HashDeck.bat is missing. Keep both files in the same folder.", 48, "HashDeck"
  WScript.Quit 1
End If

shell.CurrentDirectory = here
shell.Run """" & bat & """", 0, False
