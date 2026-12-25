; SPA's additions to Tauri's installer.
;
; The uninstall page: the user chooses which of SPA's data to remove. Everything starts
; unchecked, updates never remove data, and the installed core does the removal so it holds
; the same lock as a running SPA (storage/preview_cleanup.py).
!include nsDialogs.nsh

Var DeleteAppDataCheckboxState
Var SpaModels
Var SpaHistory
Var SpaPreferences
Var SpaModelsState
Var SpaHistoryState
Var SpaPreferencesState
Var SpaSize

!macro SPA_UNINSTALL_PAGE
; Sets $SpaSize to " (1.4 GB)", " (380 MB)" or "" for a folder under SPA's data folder.
Function un.SpaFolderSize
  Exch $R0
  Push $R1
  Push $R2
  Push $R3
  StrCpy $SpaSize ""
  ${If} ${FileExists} "$LOCALAPPDATA\SPA\$R0\*.*"
    ${GetSize} "$LOCALAPPDATA\SPA\$R0" "/S=0M" $R1 $R2 $R3
    ${If} $R1 >= 1024
      IntOp $R2 $R1 / 1024
      IntOp $R3 $R1 % 1024
      IntOp $R3 $R3 * 10
      IntOp $R3 $R3 / 1024
      StrCpy $SpaSize " ($R2.$R3 GB)"
    ${ElseIf} $R1 > 0
      StrCpy $SpaSize " ($R1 MB)"
    ${EndIf}
  ${EndIf}
  Pop $R3
  Pop $R2
  Pop $R1
  Pop $R0
FunctionEnd

Function un.SpaSelectAll
  ${NSD_Check} $SpaModels
  ${NSD_Check} $SpaHistory
  ${NSD_Check} $SpaPreferences
FunctionEnd

Function un.SpaDataPage
  ${If} $PassiveMode = 1
  ${OrIf} $UpdateMode = 1
    Abort
  ${EndIf}
  !insertmacro MUI_HEADER_TEXT "Remove SPA Preview" "Choose whether to keep your SPA data."
  nsDialogs::Create 1018
  Pop $0
  ${If} $0 == error
    Abort
  ${EndIf}

  ${NSD_CreateLabel} 0 0 100% 20u "SPA Preview will be removed from this PC. Your data stays unless you tick it below, so a later install can pick up where you left off."
  Pop $0

  Push "models"
  Call un.SpaFolderSize
  ${NSD_CreateCheckbox} 0 28u 100% 12u "Downloaded AI models and runtime$SpaSize"
  Pop $SpaModels
  ${NSD_CreateCheckbox} 0 44u 100% 12u "Chats, saved notes, automations and activity log"
  Pop $SpaHistory
  ${NSD_CreateCheckbox} 0 60u 100% 12u "Settings, connection keys, skills and website sign-ins"
  Pop $SpaPreferences

  ${NSD_CreateLink} 0 80u 60u 10u "Select all"
  Pop $0
  ${NSD_OnClick} $0 un.SpaSelectAll

  ${NSD_CreateLabel} 0 104u 100% 20u "Model files you picked from your own folders are never removed. Your data is in $LOCALAPPDATA\SPA."
  Pop $0
  ${If} $DeleteAppDataCheckboxState = 1
    Call un.SpaSelectAll
  ${EndIf}

  GetDlgItem $0 $HWNDPARENT 1
  SendMessage $0 ${WM_SETTEXT} 0 "STR:Uninstall"
  nsDialogs::Show
FunctionEnd

Function un.SpaDataLeave
  ${NSD_GetState} $SpaModels $SpaModelsState
  ${NSD_GetState} $SpaHistory $SpaHistoryState
  ${NSD_GetState} $SpaPreferences $SpaPreferencesState
  StrCpy $DeleteAppDataCheckboxState 0
FunctionEnd

UninstPage custom un.SpaDataPage un.SpaDataLeave
!macroend

!macro SPA_REMOVE_SELECTED_DATA
  ${If} $UpdateMode <> 1
    StrCpy $0 ""
    ${If} $SpaModelsState = ${BST_CHECKED}
      StrCpy $0 "$0 models"
    ${EndIf}
    ${If} $SpaHistoryState = ${BST_CHECKED}
      StrCpy $0 "$0 history"
    ${EndIf}
    ${If} $SpaPreferencesState = ${BST_CHECKED}
      StrCpy $0 "$0 preferences"
    ${EndIf}
    ${If} $DeleteAppDataCheckboxState = 1
      StrCpy $0 " models history preferences"
    ${EndIf}
    ${If} $0 != ""
    ${AndIfNot} ${FileExists} "$INSTDIR\runtime\spa-core\spa-core.exe"
      ; A damaged install must still uninstall; say where the data is instead.
      DetailPrint "SPA's core is missing, so its data was kept."
      MessageBox MB_OK|MB_ICONINFORMATION "SPA could not remove your data because some of its files are missing. The app will still be removed. You can delete $LOCALAPPDATA\SPA yourself." /SD IDOK
      StrCpy $0 ""
    ${EndIf}
    ${If} $0 != ""
      DetailPrint "Removing the SPA data you chose..."
      nsExec::ExecToStack '"$INSTDIR\runtime\spa-core\spa-core.exe" --remove-local-data$0'
      Pop $1
      Pop $2
      ${If} $1 != 0
        ; SPA is still running (it holds the data lock): stop here so nothing is half removed.
        DetailPrint "$2"
        MessageBox MB_OK|MB_ICONEXCLAMATION "SPA could not remove the data you chose. Quit SPA from its tray icon, then run the uninstaller again.$\r$\n$\r$\n$2" /SD IDOK
        SetErrorLevel 1
        Quit
      ${EndIf}
    ${EndIf}
  ${EndIf}
!macroend

!macro NSIS_HOOK_POSTUNINSTALL
  ${If} $UpdateMode <> 1
    ${If} $SpaPreferencesState = ${BST_CHECKED}
    ${OrIf} $DeleteAppDataCheckboxState = 1
      DeleteRegKey SHCTX "${MANUPRODUCTKEY}"
      DeleteRegKey /ifempty SHCTX "${MANUKEY}"
    ${EndIf}
  ${EndIf}
!macroend

; Before an upgrade copies its files: the installer only adds and overwrites, and the uninstaller
; only knows its own version's files, so a file a new version dropped would stay for good. Each
; folder below is written by this installer alone. The user's data is never here: it is in
; $LOCALAPPDATA\SPA (and an install into that folder has none of these names under runtime).
;
; SPA's window was just closed, but its core and the programs it started need a moment to end.
; Wait up to 20 seconds for them. If one still runs, clear nothing: part of an old version is
; worse than a leftover file.
!macro SPA_WAIT_FOR Program
  ${If} ${FileExists} "$INSTDIR\runtime\${Program}"
    ClearErrors
    FileOpen $R2 "$INSTDIR\runtime\${Program}" a ; fails while the program runs, changes nothing
    ${If} ${Errors}
      StrCpy $R1 "${Program}"
    ${Else}
      FileClose $R2
    ${EndIf}
  ${EndIf}
!macroend

!macro SPA_CLEAR_PREVIOUS_FILES
  Push $R0
  Push $R1
  Push $R2
  StrCpy $R0 0
  ${Do}
    StrCpy $R1 ""
    !insertmacro SPA_WAIT_FOR "spa-core\spa-core.exe"
    !insertmacro SPA_WAIT_FOR "spa-core\_internal\playwright\driver\node.exe"
    !insertmacro SPA_WAIT_FOR "llama\llama-server.exe"
    !insertmacro SPA_WAIT_FOR "llama-vulkan\llama-server.exe"
    !insertmacro SPA_WAIT_FOR "cua-driver\cua-driver.exe"
    ${If} $R1 == ""
    ${OrIf} $R0 >= 40
      ${ExitDo}
    ${EndIf}
    IntOp $R0 $R0 + 1
    Sleep 500
  ${Loop}
  ${If} $R1 == ""
    RMDir /r "$INSTDIR\runtime\spa-core"
    RMDir /r "$INSTDIR\runtime\llama"
    RMDir /r "$INSTDIR\runtime\llama-vulkan"
    RMDir /r "$INSTDIR\runtime\cua-driver"
  ${Else}
    DetailPrint "$R1 is still running, so files of the version before stay."
  ${EndIf}
  ClearErrors
  Pop $R2
  Pop $R1
  Pop $R0
!macroend

; SPA's welcome and finish pages: what the setup installs, what happens next (ADR-0039 bundles
; cua-driver; models download only after the user confirms, ADR-0020).
!macro SPA_WELCOME_TEXT
  !define MUI_WELCOMEPAGE_TITLE "Welcome to SPA, your small personal agent"
  !define MUI_WELCOMEPAGE_TITLE_3LINES
  !define MUI_WELCOMEPAGE_TEXT "SPA lives on your desktop and helps with questions, writing, files and apps. Its AI runs on this PC.$\r$\n$\r$\nSetup installs SPA, llama.cpp to run the AI model, cua-driver so SPA can work in your app windows, and Playwright so it can use websites in its own Edge window.$\r$\n$\r$\nWhen SPA starts, it helps you download a starter model (1.3 GB or more), only after you confirm.$\r$\n$\r$\nSelect Next to continue."
!macroend

!macro NSIS_HOOK_PREFINISHPAGE
  !define MUI_FINISHPAGE_TITLE "SPA is installed"
  !define MUI_FINISHPAGE_TEXT_LARGE
  !define MUI_FINISHPAGE_TEXT "Look for the little character on your desktop. On its first start, SPA welcomes you and helps you set up a starter model."
!macroend
