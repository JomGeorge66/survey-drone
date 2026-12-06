-- jetson_watch.lua: tell the ground station when the Jetson goes quiet.
--
-- The Jetson sends two MAVLink heartbeats to the Pixhawk through mavlink-router on TELEM2:
--   capture service  (surveycam)  sysid = the autopilot's own, component 100 (MAV_COMP_ID_CAMERA)
--   dashboard        (surveydash) sysid 245, component 191 (deploy/jetson/surveydash.yaml)
-- When both stop, the Jetson is off (brownout, loose power connector), hung, or the TELEM2 cable is
-- loose: send a CRITICAL STATUSTEXT, which Mission Planner shows in red on the HUD and speaks.
-- When only one stops, that service crashed: WARNING. Recovery is reported too.
-- Events go to the dataflash log as JETW (Cap/Dash = 1 if heard, Up = 1 if either is).
--
-- It only receives heartbeats and sends text: no commands, no modes, no failsafe action.
-- Install: SCR_ENABLE 1, reboot, copy this file to APM/scripts/ on the SD card, reboot.
-- Needs no other files (the header is parsed here, no MAVLink/ modules).

local TIMEOUT_MS   = 4000    -- heartbeats come at 1 Hz; no heartbeat from either for 4 s = Jetson lost
local SERVICE_TIMEOUT_MS = 6000  -- one service silent this long while the other runs = it stopped
local REPEAT_MS    = 30000   -- repeat the CRITICAL message while the Jetson stays lost
local BOOT_WAIT_MS = 120000  -- Jetson boot time; warn once if it has not appeared by then
local DASH_SYSID, DASH_COMPID = 245, 191
local CAM_COMPID = 100
local LOOP_MS = 200

local SEV_CRITICAL, SEV_WARNING, SEV_NOTICE, SEV_INFO = 2, 4, 5, 6
local HEARTBEAT_ID = 0

local own_sysid = param:get("MAV_SYSID") or param:get("SYSID_THISMAV") or 1

-- name -> {seen = ever heard, last = millis of last heartbeat, ok = currently heard}
local src = {
  capture   = {seen = false, last = 0, ok = false},
  dashboard = {seen = false, last = 0, ok = false},
}
local jetson_ok = false     -- at least one source heard
local jetson_seen = false
local lost_at = 0           -- millis when the Jetson went quiet
local last_repeat = 0
local boot_warned = false

mavlink:init(10, 1)
mavlink:register_rx_msgid(HEARTBEAT_ID)

local function now() return millis():toint() end

local function log_state()
  logger:write("JETW", "Up,Cap,Dash", "BBB",
               jetson_ok and 1 or 0, src.capture.ok and 1 or 0, src.dashboard.ok and 1 or 0)
end

-- receive_chan returns a mavlink_message_t: checksum(2) magic len incompat compat seq sysid compid msgid(3)
local function drain()
  while true do
    local msg = mavlink:receive_chan()
    if msg == nil then return end
    local sysid, compid, msgid = string.unpack("<BBI3", msg, 8)
    if msgid == HEARTBEAT_ID then
      local s = nil
      if sysid == DASH_SYSID and compid == DASH_COMPID then
        s = src.dashboard
      elseif sysid == own_sysid and compid == CAM_COMPID then
        s = src.capture
      end
      if s then
        s.last = now()
        s.seen = true
      end
    end
  end
end

local function update()
  drain()
  local t = now()
  local changed = false

  local up = false
  for _, s in pairs(src) do
    if s.seen and t - s.last < TIMEOUT_MS then up = true end
  end

  if up ~= jetson_ok then
    jetson_ok = up
    changed = true
    if up then
      if jetson_seen then
        gcs:send_text(SEV_NOTICE, string.format("Jetson back after %.0f s", (t - lost_at) / 1000))
      else
        gcs:send_text(SEV_INFO, "Jetson connected")
      end
      jetson_seen = true
      for name, s in pairs(src) do
        s.ok = s.seen and t - s.last < TIMEOUT_MS
        if not s.ok then gcs:send_text(SEV_WARNING, "Jetson: " .. name .. " not running") end
      end
    else
      for _, s in pairs(src) do s.ok = false end
      lost_at, last_repeat = t, t
      gcs:send_text(SEV_CRITICAL, "JETSON LOST: no heartbeat (power/cable?)")
    end
  elseif up then
    -- One service alone. It gets the longer timeout so that in a brownout (heartbeats on independent
    -- 1 Hz timers, up to 1 s apart) the whole Jetson is declared lost first and no single-service
    -- warning is sent.
    for name, s in pairs(src) do
      local age = t - s.last
      if s.ok and age >= SERVICE_TIMEOUT_MS then
        s.ok, changed = false, true
        gcs:send_text(SEV_WARNING, "Jetson: " .. name .. " stopped (no heartbeat)")
      elseif not s.ok and s.seen and age < TIMEOUT_MS then
        s.ok, changed = true, true
        gcs:send_text(SEV_INFO, "Jetson: " .. name .. " back")
      end
    end
  elseif jetson_seen and t - last_repeat >= REPEAT_MS then
    last_repeat = t
    gcs:send_text(SEV_CRITICAL, string.format("JETSON LOST for %.0f s", (t - lost_at) / 1000))
  end

  if not jetson_seen and not boot_warned and t > BOOT_WAIT_MS then
    boot_warned = true
    gcs:send_text(SEV_WARNING, "Jetson not seen since boot")
  end

  if changed then log_state() end
  return update, LOOP_MS
end

gcs:send_text(SEV_INFO, string.format("Jetson watch running (sysid %d)", own_sysid))
return update, 1000
