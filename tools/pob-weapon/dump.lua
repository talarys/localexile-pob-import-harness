-- harness (r3): the equipped weapons' own numbers in PoB, for EB_BUILD_XML: the item's local physical damage, attack rate and
-- critical strike chance (PoB's weaponData1 / weaponData2, built from the item's rolled modifiers, quality included).
if EB_Inflate then Inflate = EB_Inflate end
local file = assert(io.open(EB_BUILD_XML, "rb")); local xml = file:read("*a"); file:close()
loadBuildFromXML(xml, EB_BUILD_XML); runCallback("OnFrame"); runCallback("OnFrame")
local mode = __mainObject__.main.modes["BUILD"]
if not mode.calcsTab.mainOutput then mode.calcsTab:BuildOutput() end
local env = mode.calcsTab.mainEnv
local function pick(w, slot)
	if not w or type(w) ~= "table" or not w.type then return nil end
	local it = env.player.itemList and env.player.itemList[slot]
	return { base = it and it.baseName or nil, name = it and it.name or nil, type = w.type, physMin = w.PhysicalMin, physMax = w.PhysicalMax, attackRate = w.AttackRate, critChance = w.CritChance,
		range = w.range }
end
local json = require("dkjson")
local out = assert(io.open(EB_OUT, "wb"))
out:write(json.encode({ main = pick(env.player.weaponData1, "Weapon 1"), off = pick(env.player.weaponData2, "Weapon 2") }))
out:close()
