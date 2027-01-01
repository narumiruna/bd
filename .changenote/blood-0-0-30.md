---
codemode: patch
---

Build bd and CodeMode with Blood 0.0.30 and its matching packages. For `bd --codemode blood` on Linux, replace Blood 0.0.28 at `/opt/blood` with 0.0.30 and reinstall the optional runtime. The bundled interpreter needs no extra setup. Blood callers of `tui.Terminal.open()` must now pass standard input with `tui.Terminal.open(std.os.from_raw(0))?`.
