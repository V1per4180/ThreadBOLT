-- Cold-path verification script for Lua 5.4: exercises opcodes not used in train.lua
local mt = {
  __add = function(a, b) return { v = a.v + b.v } end,
  __tostring = function(a) return "V:" .. tostring(a.v) end
}
local a = setmetatable({ v = 10 }, mt)
local b = setmetatable({ v = 32 }, mt)
local c = setmetatable(a + b, mt)
local p = (-c.v) // 3
local q = (~p) ^ 2
local co = coroutine.create(function(...)
  local s = 0
  for _, x in ipairs({...}) do s = s + x end
  coroutine.yield(s)
  return s * 2
end)
local ok1, r1 = coroutine.resume(co, 1, 2, 3, 4)
local ok2, r2 = coroutine.resume(co)
local ok3, err = pcall(function() error("boom") end)
print(string.format("COLD=%s|%s|%s|%s|%s|%s|%s",
  tostring(c), tostring(p), tostring(q), tostring(ok1), tostring(r1), tostring(r2), tostring(ok3)))
