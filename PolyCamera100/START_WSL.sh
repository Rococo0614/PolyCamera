#!/usr/bin/env bash
set -eu
cd -- "$(dirname -- "$0")"
if ! command -v cmd.exe >/dev/null || ! command -v wslpath >/dev/null; then
  echo '没有可用的 Windows 互操作接口。请从装有 Speos 的 Windows 系统打开 START.cmd。' >&2
  exit 2
fi
case "$(wslpath -w "$PWD")" in
  [a-zA-Z]:*) ;;
  *) echo '请将完整文件夹解压到 Windows 盘（例如 /mnt/c/PolyCamera100），再用 bash START_WSL.sh。' >&2; exit 2;;
esac
exec cmd.exe /D /C START.cmd
