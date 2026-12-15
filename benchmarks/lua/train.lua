-- Training workload for Lua 5.4: exercises diverse bytecode opcodes
local function run_mix(iters, seed)
  local acc = seed
  local t = {3, 7, 11, 13, 17, 19, 23, 29}
  local s = "bolt"
  local function step(x, y)
    return ((x * 13 + y) ~ (x >> 2)) & 0x7fffffff
  end
  for i = 1, iters do
    local idx = (i % 8) + 1
    local v = t[idx]
    if (i & 3) == 0 then
      acc = step(acc, v)
    elseif (i & 3) == 1 then
      acc = (acc + v * 7 - (i % 5)) & 0x7fffffff
    elseif (i & 3) == 2 then
      acc = (acc ~ ((v << 3) | (i & 7))) & 0x7fffffff
    else
      t[idx] = ((v + (acc & 15)) % 97) + 1
      acc = (acc + #s + t[idx]) & 0x7fffffff
    end
  end
  return acc
end

local r = run_mix(1500000, 12345)
print(string.format("CHECKSUM=%d", r))
