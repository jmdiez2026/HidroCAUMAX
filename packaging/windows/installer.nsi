; Compiled by scripts/build_windows_installer.py from the verified release ZIP.
; PAYLOAD_INCLUDE supplies only literal File/Delete/RMDir instructions.
Unicode true
RequestExecutionLevel user
ManifestDPIAware true
ManifestSupportedOS all
SetCompressor /SOLID lzma
SetCompressorDictSize 32
SetDatablockOptimize on
SetDateSave off
SetOverwrite on

!include "MUI2.nsh"
!include "nsDialogs.nsh"
!include "LogicLib.nsh"
!include "FileFunc.nsh"
!include "${PAYLOAD_INCLUDE}"

!ifdef HCAU_PREVIEW_PROFILE
  !define HCAU_PRODUCT_NAME "HidroCAUMAX PRUEBA"
  !define HCAU_PROFILE_NAME "${HCAU_PREVIEW_PROFILE}"
  !define HCAU_PROFILE_DESCRIPTION "HidroCAUMAX PRUEBA se instalará en su perfil de pruebas de QGIS."
!else
  !define HCAU_PRODUCT_NAME "HidroCAUMAX"
  !define HCAU_PROFILE_NAME "default"
  !define HCAU_PROFILE_DESCRIPTION "HidroCAUMAX se instalará automáticamente en el perfil predeterminado de QGIS."
!endif

; The public family name is distinct from the full technical patch revision.
!define HCAU_DISPLAY_NAME "${HCAU_PRODUCT_NAME} ${HCAU_PUBLIC_VERSION}"

Name "${HCAU_DISPLAY_NAME}"
OutFile "${HCAU_OUTPUT}"
Icon "${HCAU_ICON}"
UninstallIcon "${HCAU_ICON}"
BrandingText "${HCAU_DISPLAY_NAME} · complemento para QGIS 3"
VIProductVersion "${HCAU_VERSION}.0"
VIAddVersionKey /LANG=1034 "ProductName" "${HCAU_DISPLAY_NAME}"
VIAddVersionKey /LANG=1034 "ProductVersion" "${HCAU_VERSION}"
VIAddVersionKey /LANG=1034 "FileVersion" "${HCAU_VERSION}"
VIAddVersionKey /LANG=1034 "FileDescription" "Instalador de ${HCAU_DISPLAY_NAME} para QGIS 3"
VIAddVersionKey /LANG=1034 "LegalCopyright" "HidroCAUMAX · JM"

Var ProfilesRoot
Var ProfileName
Var ProfilePath
Var ResultsPath
Var ProfileCombo
Var DestinationText
Var Dialog
Var FindHandle
Var FindName
Var OperationDir
Var StageDir
Var BackupDir
Var MovedPrevious
Var RegistryKey
Var Installed

!define MUI_ICON "${HCAU_ICON}"
!define MUI_UNICON "${HCAU_ICON}"
!define MUI_WELCOMEFINISHPAGE_BITMAP "${HCAU_WIZARD_BITMAP}"
!define MUI_ABORTWARNING
!define MUI_WELCOMEPAGE_TITLE "${HCAU_DISPLAY_NAME}"
!ifdef HCAU_PREVIEW_PROFILE
  !define MUI_WELCOMEPAGE_TEXT "Instala HidroCAUMAX PRUEBA en el perfil ${HCAU_PROFILE_NAME} de QGIS 3.$\r$\n$\r$\nLos resultados y los datos de referencia se guardan dentro del perfil de pruebas.$\r$\n$\r$\nCierra QGIS antes de continuar. No se necesitan permisos de administrador."
!else
  !define MUI_WELCOMEPAGE_TEXT "Instala HidroCAUMAX en el perfil habitual de QGIS 3 (default).$\r$\n$\r$\nEl complemento oficial CAUMAX se instala y se activa por separado en QGIS.$\r$\n$\r$\nCierra QGIS antes de continuar. No se necesitan permisos de administrador."
!endif
!insertmacro MUI_PAGE_WELCOME
Page custom ProfilePage ProfilePageLeave
!insertmacro MUI_PAGE_INSTFILES
!define MUI_FINISHPAGE_TITLE "${HCAU_DISPLAY_NAME} instalado"
!ifdef HCAU_PREVIEW_PROFILE
  !define MUI_FINISHPAGE_TEXT "Destino: $INSTDIR$\r$\n$\r$\nResultados: $ResultsPath$\r$\n$\r$\nPara usar esta versión, abre en QGIS el perfil ${HCAU_PROFILE_NAME}."
!else
  !define MUI_FINISHPAGE_TEXT "Abre QGIS con el perfil default. Si no ves la barra de HidroCAUMAX, activa HidroCAUMAX en Complementos > Administrar e instalar complementos.$\r$\n$\r$\nLos resultados se guardan en C:\HidroCAUMAX."
!endif
!insertmacro MUI_PAGE_FINISH
!insertmacro MUI_UNPAGE_CONFIRM
!insertmacro MUI_UNPAGE_INSTFILES
!insertmacro MUI_UNPAGE_FINISH
!insertmacro MUI_LANGUAGE "Spanish"

Function .onInit
  SetShellVarContext current
  StrCpy $ProfilesRoot "$APPDATA\QGIS\QGIS3\profiles"
  StrCpy $ProfileName "${HCAU_PROFILE_NAME}"
  StrCpy $MovedPrevious "0"
  StrCpy $Installed "0"
  StrCpy $OperationDir ""
  StrCpy $StageDir ""
  StrCpy $BackupDir "No existía una instalación anterior."
  ; A silent run would bypass the visible profile/destination review.
  IfSilent 0 +3
    SetErrorLevel 2
    Quit
FunctionEnd

Function UpdateDestination
  ; Each build has one fixed QGIS profile and one results location.
  StrCpy $ProfilePath "$ProfilesRoot\$ProfileName"
!ifdef HCAU_PREVIEW_PROFILE
  StrCpy $ResultsPath "$ProfilePath\HidroCAUMAX"
!else
  StrCpy $ResultsPath "C:\HidroCAUMAX"
!endif
  StrCpy $INSTDIR "$ProfilePath\python\plugins\caumax_consulta"
  ${NSD_SetText} $DestinationText $INSTDIR
FunctionEnd

Function ProfilePage
  !insertmacro MUI_HEADER_TEXT "Destino de instalación" "${HCAU_PROFILE_DESCRIPTION}"
  nsDialogs::Create 1018
  Pop $Dialog
  StrCmp $Dialog error 0 +2
    Abort
  ${NSD_CreateLabel} 0 0 100% 14u "Código del complemento:"
  Pop $0
  ${NSD_CreateMLText} 0 18u 100% 31u ""
  Pop $DestinationText
  SendMessage $DestinationText ${EM_SETREADONLY} 1 0
  Call UpdateDestination
  ${NSD_CreateLabel} 0 62u 100% 24u "Resultados: $ResultsPath"
  Pop $0
  nsDialogs::Show
FunctionEnd

Function ProfilePageLeave
  Call UpdateDestination
  StrCpy $RegistryKey "Software\Microsoft\Windows\CurrentVersion\Uninstall\HidroCAUMAX-QGIS3-$ProfileName"
  IfFileExists "$INSTDIR\." 0 profile_accepted
  ReadINIStr $0 "$INSTDIR\metadata.txt" "general" "name"
  StrCpy $0 $0 11
  StrCmp $0 "HidroCAUMAX" profile_accepted
    MessageBox MB_OK|MB_ICONSTOP "El destino existe, pero no se reconoce como HidroCAUMAX. No se modificará:$\r$\n$INSTDIR"
    Abort
  profile_accepted:
FunctionEnd

Function CleanupStage
  StrCmp $StageDir "" cleanup_end
  !insertmacro HCAU_DELETE_PAYLOAD "$StageDir"
  !insertmacro HCAU_DELETE_METADATA "$StageDir"
  !insertmacro HCAU_REMOVE_EMPTY_DIRS "$StageDir"
  Delete "$StageDir\HidroCAUMAX_payload_manifest.json"
  Delete "$StageDir\HidroCAUMAX-install.ini"
  Delete "$StageDir\uninstall-HidroCAUMAX.exe"
  RMDir "$StageDir"
  StrCmp $OperationDir "" cleanup_end
  ; Non-recursive: a previous installation is never removed by cleanup.
  RMDir "$OperationDir"
  cleanup_end:
FunctionEnd

Function RestorePrevious
  StrCmp $MovedPrevious "1" 0 restore_end
  IfFileExists "$INSTDIR\." restore_end
  ClearErrors
  Rename "$BackupDir" "$INSTDIR"
  IfErrors restore_failed
  StrCpy $MovedPrevious "0"
  DetailPrint "Se ha restaurado la instalación anterior."
  Goto restore_end
  restore_failed:
  MessageBox MB_OK|MB_ICONSTOP "No se ha podido restaurar automáticamente la instalación anterior. Sus archivos están conservados en:$\r$\n$BackupDir$\r$\n$\r$\nDestino original: $INSTDIR"
  restore_end:
FunctionEnd

Function .onInstFailed
  Call RestorePrevious
  Call CleanupStage
FunctionEnd

Section "HidroCAUMAX" Main
  SectionIn RO
  ClearErrors
  CreateDirectory "$ProfilePath\python\plugins"
  CreateDirectory "$ProfilePath\python\.HidroCAUMAX-install"
  GetTempFileName $OperationDir "$ProfilePath\python\.HidroCAUMAX-install"
  IfErrors prepare_failed
  Delete "$OperationDir"
  CreateDirectory "$OperationDir"
  StrCpy $StageDir "$OperationDir\new"
  StrCpy $BackupDir "$OperationDir\previous"
  CreateDirectory "$StageDir"
  IfErrors prepare_failed
  !insertmacro HCAU_INSTALL_PAYLOAD "$StageDir"
  ; Prepare external result folders before replacing code.
  ; Never delete or overwrite results from any earlier QGIS installation.
  ClearErrors
  CreateDirectory "$ResultsPath"
  IfErrors results_failed
  CreateDirectory "$ResultsPath\Capas_Generadas"
  IfErrors results_failed
  CreateDirectory "$ResultsPath\Informes"
  IfErrors results_failed
  CreateDirectory "$ResultsPath\PdRecortes"
  IfErrors results_failed
  CreateDirectory "$ResultsPath\PoRecortes"
  IfErrors results_failed
  CreateDirectory "$ResultsPath\ResolucionMejorada"
  IfErrors results_failed
  CreateDirectory "$ResultsPath\VISTA3D"
  IfErrors results_failed
  ; Rename previous application projects without overwriting existing results.
  ; If both directories already exist, the Python plugin safely merges them
  ; on startup; no old file is ever deleted on a collision.
  IfFileExists "$ResultsPath\Proyectos\." 0 applications_ready
    IfFileExists "$ResultsPath\IC-5.2 Aplicaciones\." applications_merge_pending
    ClearErrors
    Rename "$ResultsPath\Proyectos" "$ResultsPath\IC-5.2 Aplicaciones"
    IfErrors applications_merge_pending
    Goto applications_ready
  applications_merge_pending:
    DetailPrint "Hay aplicaciones antiguas en Proyectos; HidroCAUMAX conciliará las carpetas sin sobrescribir."
  applications_ready:
  CreateDirectory "$ResultsPath\IC-5.2 Aplicaciones"
  IfErrors results_failed
  ; Install the bundled P₀ grids on first installation.
  ; If a destination exists, preserve its bytes, even when the file differs.
  IfFileExists "$ResultsPath\ResolucionMejorada\Po_Spain_CLC2000_100x100_30N_AdrLBallesteros.tif" po_tif_done
    ClearErrors
    CopyFiles /SILENT "$StageDir\ResolucionMejorada\Po_Spain_CLC2000_100x100_30N_AdrLBallesteros.tif" "$ResultsPath\ResolucionMejorada"
    IfErrors results_failed
  po_tif_done:
  IfFileExists "$ResultsPath\ResolucionMejorada\Po_Spain_CLC2000_100x100_30N_AdrLBallesteros.tif.aux.xml" po_aux_done
    ClearErrors
    CopyFiles /SILENT "$StageDir\ResolucionMejorada\Po_Spain_CLC2000_100x100_30N_AdrLBallesteros.tif.aux.xml" "$ResultsPath\ResolucionMejorada"
    IfErrors results_failed
  po_aux_done:
  IfFileExists "$ResultsPath\ResolucionMejorada\Po_Spain_CLC2000_500x500_30N_MITECO.tif" po_caumax_done
    ClearErrors
    CopyFiles /SILENT "$StageDir\ResolucionMejorada\Po_Spain_CLC2000_500x500_30N_MITECO.tif" "$ResultsPath\ResolucionMejorada"
    IfErrors results_failed
    IfFileExists "$ResultsPath\ResolucionMejorada\Po_Spain_CLC2000_500x500_30N_MITECO.json" po_caumax_done
    ClearErrors
    CopyFiles /SILENT "$StageDir\ResolucionMejorada\Po_Spain_CLC2000_500x500_30N_MITECO.json" "$ResultsPath\ResolucionMejorada"
    IfErrors results_failed
  po_caumax_done:
  DetailPrint "Referencias P₀ preparadas en $ResultsPath\ResolucionMejorada"
  SetOutPath "$StageDir"
  File /oname=HidroCAUMAX_payload_manifest.json "${HCAU_PROOF}"
  WriteINIStr "$StageDir\HidroCAUMAX-install.ini" "install" "id" "caumax_consulta"
  WriteINIStr "$StageDir\HidroCAUMAX-install.ini" "install" "version" "${HCAU_VERSION}"
  WriteINIStr "$StageDir\HidroCAUMAX-install.ini" "install" "payload_sha256" "${HCAU_PAYLOAD_SHA256}"
  WriteINIStr "$StageDir\HidroCAUMAX-install.ini" "install" "target" "$INSTDIR"
  WriteINIStr "$StageDir\HidroCAUMAX-install.ini" "install" "profile_name" "$ProfileName"
  WriteUninstaller "$StageDir\uninstall-HidroCAUMAX.exe"
  IfErrors prepare_failed
  ; All new files have been written before the current plugin is touched.
  SetOutPath "$ProfilePath\python"
  IfFileExists "$INSTDIR\." 0 install_new
  ClearErrors
  Rename "$INSTDIR" "$BackupDir"
  IfErrors backup_failed
  StrCpy $MovedPrevious "1"
  install_new:
  ClearErrors
  Rename "$StageDir" "$INSTDIR"
  IfErrors activate_failed
  StrCpy $Installed "1"
  StrCpy $StageDir ""
  WriteRegStr HKCU "$RegistryKey" "DisplayName" "${HCAU_DISPLAY_NAME} · QGIS 3 · $ProfileName"
  WriteRegStr HKCU "$RegistryKey" "DisplayVersion" "${HCAU_VERSION}"
  WriteRegStr HKCU "$RegistryKey" "Publisher" "JM"
  WriteRegStr HKCU "$RegistryKey" "InstallLocation" "$INSTDIR"
  WriteRegStr HKCU "$RegistryKey" "DisplayIcon" "$INSTDIR\uninstall-HidroCAUMAX.exe"
  WriteRegStr HKCU "$RegistryKey" "UninstallString" '$\"$INSTDIR\uninstall-HidroCAUMAX.exe$\"'
  WriteRegDWORD HKCU "$RegistryKey" "NoModify" 1
  WriteRegDWORD HKCU "$RegistryKey" "NoRepair" 1
  WriteRegDWORD HKCU "$RegistryKey" "EstimatedSize" ${HCAU_ESTIMATED_KB}
  ${If} $MovedPrevious == "1"
    DetailPrint "Copia anterior conservada: $BackupDir"
  ${Else}
    RMDir "$OperationDir"
    StrCpy $BackupDir "No existía una instalación anterior."
  ${EndIf}
  DetailPrint "${HCAU_PRODUCT_NAME} instalado en $INSTDIR"
  Goto install_end
  results_failed:
    Call CleanupStage
    MessageBox MB_OK|MB_ICONSTOP "No se han podido preparar los resultados en $ResultsPath. Comprueba los permisos de escritura. La instalación anterior sigue intacta."
    SetErrorLevel 1
    Abort
  prepare_failed:
    Call CleanupStage
    MessageBox MB_OK|MB_ICONSTOP "No se han podido preparar los archivos. Comprueba permisos y espacio libre. La instalación anterior no se ha sustituido."
    SetErrorLevel 1
    Abort
  backup_failed:
    Call CleanupStage
    MessageBox MB_OK|MB_ICONSTOP "No se puede apartar la instalación anterior. Cierra QGIS y vuelve a intentarlo. Sus archivos se han conservado."
    SetErrorLevel 1
    Abort
  activate_failed:
    Call RestorePrevious
    Call CleanupStage
    MessageBox MB_OK|MB_ICONSTOP "No se ha podido activar la nueva instalación. Consulta los detalles de restauración y cierra QGIS antes de reintentarlo."
    SetErrorLevel 1
    Abort
  install_end:
SectionEnd

Function un.onInit
  SetShellVarContext current
  ReadINIStr $0 "$INSTDIR\HidroCAUMAX-install.ini" "install" "id"
  StrCmp $0 "caumax_consulta" 0 uninstall_refused
  ReadINIStr $0 "$INSTDIR\HidroCAUMAX-install.ini" "install" "payload_sha256"
  StrCmp $0 "${HCAU_PAYLOAD_SHA256}" 0 uninstall_refused
  ; A QGIS ZIP update may leave this older uninstaller behind.
  ReadINIStr $0 "$INSTDIR\metadata.txt" "general" "version"
  StrCmp $0 "${HCAU_VERSION}" 0 uninstall_refused
  ReadINIStr $0 "$INSTDIR\metadata.txt" "general" "name"
  StrCpy $0 $0 11
  StrCmp $0 "HidroCAUMAX" 0 uninstall_refused
  ReadINIStr $0 "$INSTDIR\HidroCAUMAX-install.ini" "install" "target"
  GetFullPathName $0 "$0"
  GetFullPathName $1 "$INSTDIR"
  StrCmp $0 $1 0 uninstall_refused
  ReadINIStr $ProfileName "$INSTDIR\HidroCAUMAX-install.ini" "install" "profile_name"
!ifdef HCAU_PREVIEW_PROFILE
  StrCmp $ProfileName "${HCAU_PROFILE_NAME}" 0 uninstall_refused
!endif
  StrCmp $ProfileName "" uninstall_refused
  StrCmp $ProfileName "." uninstall_refused
  StrCmp $ProfileName ".." uninstall_refused
  System::Call 'shlwapi::PathIsFileSpecW(w "$ProfileName") i.r0'
  StrCmp $0 "0" uninstall_refused
  GetFullPathName $0 "$APPDATA\QGIS\QGIS3\profiles\$ProfileName\python\plugins\caumax_consulta"
  StrCmp $0 $1 0 uninstall_refused
  StrCpy $RegistryKey "Software\Microsoft\Windows\CurrentVersion\Uninstall\HidroCAUMAX-QGIS3-$ProfileName"
  Return
  uninstall_refused:
  MessageBox MB_OK|MB_ICONSTOP "No se reconoce esta instalación, o el desinstalador corresponde a una copia anterior. No se eliminará ningún archivo."
  Abort
FunctionEnd

Section "Uninstall"
  SetOutPath "$TEMP"
  ClearErrors
  !insertmacro HCAU_DELETE_PAYLOAD "$INSTDIR"
  IfErrors uninstall_locked
  ; Keep the version guard until every program file has been removed, so a
  ; locked file leaves this same uninstaller usable after QGIS is closed.
  !insertmacro HCAU_DELETE_METADATA "$INSTDIR"
  IfErrors uninstall_locked
  !insertmacro HCAU_REMOVE_EMPTY_DIRS "$INSTDIR"
  Delete "$INSTDIR\HidroCAUMAX_payload_manifest.json"
  Delete "$INSTDIR\HidroCAUMAX-install.ini"
  Delete "$INSTDIR\uninstall-HidroCAUMAX.exe"
  RMDir "$INSTDIR"
  DeleteRegKey HKCU "$RegistryKey"
  DetailPrint "Se han retirado los archivos propios. Se conservan datos, configuración, otros perfiles y copias anteriores."
  Goto uninstall_end
  uninstall_locked:
  MessageBox MB_OK|MB_ICONEXCLAMATION "Algunos archivos están en uso. Cierra QGIS y ejecuta de nuevo este desinstalador. Se conserva el registro para poder reintentarlo."
  SetErrorLevel 1
  Abort
  uninstall_end:
SectionEnd
