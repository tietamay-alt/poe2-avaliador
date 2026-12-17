"""Roda o Path of Building (PoE2) sem janela, com o PRÓPRIO Lua dele (runtime/lua51.dll, um LuaJIT que entende
'+='), carregado pelo ctypes. Só biblioteca padrão.

  python luapob.py <pasta do PoB> "<código lua>"
"""
import ctypes, os, sys
from pathlib import Path


class Lua:
    def __init__(self, pob):
        self.pob = Path(pob)
        rt = self.pob / "runtime"
        os.add_dll_directory(str(rt))
        self.L_dll = ctypes.CDLL(str(rt / "lua51.dll"))
        d = self.L_dll
        d.luaL_newstate.restype = ctypes.c_void_p
        d.luaL_openlibs.argtypes = [ctypes.c_void_p]
        d.luaL_loadstring.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        d.lua_pcall.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int]
        d.lua_tolstring.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
        d.lua_tolstring.restype = ctypes.c_char_p
        d.lua_settop.argtypes = [ctypes.c_void_p, ctypes.c_int]
        d.lua_gettop.argtypes = [ctypes.c_void_p]
        self.L = d.luaL_newstate()
        d.luaL_openlibs(self.L)
        src = str(self.pob / "src").replace("\\", "/")
        rtl = str(rt).replace("\\", "/")
        self.run(f'package.path = "{rtl}/lua/?.lua;{rtl}/lua/?/init.lua;" .. package.path\n'
                 f'package.cpath = "{rtl}/?.dll;" .. package.cpath\n'
                 'arg = {}')
        os.chdir(self.pob / "src")

    def run(self, codigo):
        """Roda e devolve o que o código retornar (como texto)."""
        d = self.L_dll
        top = d.lua_gettop(self.L)
        if d.luaL_loadstring(self.L, codigo.encode("utf-8")) or d.lua_pcall(self.L, 0, 1, 0):
            erro = d.lua_tolstring(self.L, -1, None)
            d.lua_settop(self.L, top)
            raise RuntimeError((erro or b"?").decode("utf-8", "replace"))
        r = d.lua_tolstring(self.L, -1, None)
        d.lua_settop(self.L, top)
        return r.decode("utf-8", "replace") if r else None


if __name__ == "__main__":
    lua = Lua(sys.argv[1])
    print(lua.run(sys.argv[2]))
