-- harness: which modifiers make up a stat in PoB (player modDB tabulated), for EB_BUILD_XML; names in EB_MODS (comma list)
if EB_Inflate then Inflate = EB_Inflate end
local file = assert(io.open(EB_BUILD_XML, "rb")); local xml = file:read("*a"); file:close()
loadBuildFromXML(xml, EB_BUILD_XML); runCallback("OnFrame"); runCallback("OnFrame")
local mode = __mainObject__.main.modes["BUILD"]
local env = mode.calcsTab.mainEnv
local out = assert(io.open(EB_OUT, "wb"))
for name in string.gmatch(os.getenv("EB_MODS"), "[^,]+") do
  for _, kind in ipairs({"BASE", "INC", "MORE", "FLAG"}) do
    local ok, rows = pcall(function() return env.player.modDB:Tabulate(kind, nil, name) end)
    if ok and rows then
      for _, r in ipairs(rows) do
        local m = r.mod
        out:write(string.format("%s\t%s\t%s\t%s\t%s\n", name, kind, tostring(r.value), tostring(m.source), tostring(m.name)))
      end
    end
  end
end
out:close()
