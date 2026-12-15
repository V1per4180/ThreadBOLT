-- Test workload for Lua 5.4: spectral-norm + binary-trees + VM mix (distinct from train.lua)
local function A(i, j)
  local ij = i + j - 1
  return 1.0 / (ij * (ij - 1) * 0.5 + i)
end

local function Av(x, y, N)
  for i = 1, N do
    local a = 0
    for j = 1, N do a = a + x[j] * A(i, j) end
    y[i] = a
  end
end

local function Atv(x, y, N)
  for i = 1, N do
    local a = 0
    for j = 1, N do a = a + x[j] * A(j, i) end
    y[i] = a
  end
end

local function AtAv(x, y, t, N)
  Av(x, t, N)
  Atv(t, y, N)
end

local function spectral_norm(N)
  local u, v, t = {}, {}, {}
  for i = 1, N do u[i] = 1 end
  for _ = 1, 10 do
    AtAv(u, v, t, N)
    AtAv(v, u, t, N)
  end
  local vBv, vv = 0, 0
  for i = 1, N do
    local ui, vi = u[i], v[i]
    vBv = vBv + ui * vi
    vv = vv + vi * vi
  end
  return math.sqrt(vBv / vv)
end

local function BottomUpTree(depth)
  if depth > 0 then
    depth = depth - 1
    local left, right = BottomUpTree(depth), BottomUpTree(depth)
    return { left, right }
  else
    return { }
  end
end

local function ItemCheck(tree)
  if tree[1] then
    return 1 + ItemCheck(tree[1]) + ItemCheck(tree[2])
  else
    return 1
  end
end

local function run_trees(maxd)
  local sum = 0
  for d = 4, maxd, 2 do
    local iters = 1 << (maxd - d + 4)
    local check = 0
    for _ = 1, iters do
      check = check + ItemCheck(BottomUpTree(d))
    end
    sum = sum + check
  end
  return sum
end

local function run_vm_mix(iters, seed)
  local acc = seed
  local t = {5, 9, 14, 21, 27, 33, 41, 55}
  for i = 1, iters do
    local k = (i % 8) + 1
    local x = t[k]
    if (i & 3) == 0 then
      acc = (acc + x * 11) & 0x7fffffff
    elseif (i & 3) == 1 then
      acc = (acc ~ (x << 4)) & 0x7fffffff
    elseif (i & 3) == 2 then
      acc = (acc - (x >> 1) + i) & 0x7fffffff
    else
      t[k] = ((x + 17) % 101) + 1
      acc = (acc + t[k]) & 0x7fffffff
    end
  end
  return acc
end

local sn = spectral_norm(350)
local bt = run_trees(11)
local vm = run_vm_mix(6000000, 98765)
print(string.format("CHECKSUM=%.9f|%d|%d", sn, bt, vm))
