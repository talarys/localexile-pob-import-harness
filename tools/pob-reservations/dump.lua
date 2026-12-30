-- harness: every skill PoB reserves life or mana for (ManaReservedBase / LifeReservedBase), one TSV line each
if EB_Inflate then Inflate = EB_Inflate end
local file = assert(io.open(EB_BUILD_XML, "rb")); local xml = file:read("*a"); file:close()
loadBuildFromXML(xml, EB_BUILD_XML); runCallback("OnFrame"); runCallback("OnFrame")
local mode = __mainObject__.main.modes["BUILD"]
if not mode.calcsTab.mainOutput then mode.calcsTab:BuildOutput() end
local env = mode.calcsTab.mainEnv
local out = assert(io.open(EB_OUT, "wb"))
for _, s in ipairs(env.player.activeSkillList) do
  local d = s.skillData
  local m, l = d.ManaReservedBase or 0, d.LifeReservedBase or 0
  if m > 0 or l > 0 then
    local sup = {}
    for _, e in ipairs(s.effectList or {}) do if e.grantedEffect.support then table.insert(sup, e.grantedEffect.id) end end
    out:write(string.format("%s\t%d\t%d\t%s\t%s\n", s.activeEffect.grantedEffect.id, m, l, table.concat(sup, ","), tostring(s.activeEffect.srcInstance and s.activeEffect.srcInstance.fromItem)))
  end
end
out:close()
