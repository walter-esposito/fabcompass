; Disinstallazione: toglie l'avvio con Windows della modalita' server
; (services/server_mode.py). Non durante un aggiornamento, che passa /UPDATE.
!macro NSIS_HOOK_POSTUNINSTALL
  ${If} $UpdateMode <> 1
    DeleteRegValue HKCU "Software\Microsoft\Windows\CurrentVersion\Run" "FabCompass"
  ${EndIf}
!macroend
