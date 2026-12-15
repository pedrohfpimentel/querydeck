# Pergunta se `mysql <banco>` deve abrir no QueryDeck em vez do cliente padrão.
# Para ativar, adicione ao ~/.zshrc:
#   source "/caminho/para/querydeck/shell/querydeck.zsh"

: ${QUERYDECK_BIN:="${${(%):-%x}:A:h:h}/.venv/bin/querydeck"}

mysql() {
  local arg interactive=1
  # Só oferece o QueryDeck num terminal de verdade: nada de pipes, arquivos
  # redirecionados (mysql banco < dump.sql) ou comandos com -e/--help.
  [[ -t 0 && -t 1 && -x $QUERYDECK_BIN ]] || interactive=0
  for arg in "$@"; do
    case $arg in
      -e|-e*|--execute*|--help|-V|--version|--batch|-B) interactive=0 ;;
    esac
  done

  if (( interactive )); then
    local answer
    read -k 1 "answer?Abrir no QueryDeck? [S/n] "
    [[ $answer == $'\n' ]] || echo
    if [[ $answer != [nN] ]]; then
      "$QUERYDECK_BIN" "$@"
      return
    fi
  fi
  command mysql "$@"
}
