#!/opt/nexus-optical-monitor/venv/bin/python
import json
import os
import re
import sqlite3
import subprocess
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

DB = "/opt/nexus-optical-monitor/data/optical.db"
HOST = "127.0.0.1"
PORT = 8088

DEVICES = {
    "backbone-core-1": {
        "name": "Backbone-Core-1",
        "ip": "172.28.28.1",
        "prefix": "backbone-core-1:",
        "snmp_config": "/opt/nexus-optical-monitor/snmpconf-backbone-core-1"
    },
    "backbone-core-2": {
        "name": "Backbone-Core-2",
        "ip": "172.28.28.2",
        "prefix": "backbone-core-2:",
        "snmp_config": "/opt/nexus-optical-monitor/snmpconf"
    },
    "backbone-core-3-100g": {
        "name": "Backbone-Core-3-100G",
        "ip": "172.28.28.3",
        "prefix": None,
        "snmp_config": "/opt/nexus-optical-monitor/snmpconf"
    },
    "backbone-felicity-1": {
        "name": "Backbone-Felicity-1",
        "ip": "172.28.28.100",
        "prefix": "backbone-felicity-1:",
        "snmp_config": "/opt/nexus-optical-monitor/snmpconf-backbone-felicity-1"
    },
    "core-upstream": {
        "name": "Core-Upstream",
        "ip": "10.59.35.254",
        "prefix": "core-upstream:",
        "snmp_config": "/opt/nexus-optical-monitor/snmpconf-backbone-felicity-1"
    },
    "panthapath-nx9k-100g": {
        "name": "Panthapath-NX9k-100G",
        "ip": "172.28.28.21",
        "prefix": "panthapath-nx9k-100g:",
        "snmp_config": "/opt/nexus-optical-monitor/snmpconf-panthapath-nx9k"
    },
    "backbone-core-crs-317-scl": {
        "name": "Backbone-Core-CRS-317-SCL",
        "ip": "172.28.29.10",
        "prefix": "backbone-core-crs-317-scl:",
        "snmp_config": "/opt/nexus-optical-monitor/snmpconf-backbone-core-crs-317-scl"
    }
}

HTML = r"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Nexus Optical Monitoring</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#101827;color:#e5eaf2;font-family:Arial,sans-serif}
header{padding:22px 28px;background:#172337;border-bottom:1px solid #293950}
h1{margin:0;font-size:23px}
.sub{color:#9eacc0;margin-top:7px;font-size:13px}
main{padding:24px;max-width:1500px;margin:auto}
.tabs{display:flex;gap:10px;margin-bottom:20px;flex-wrap:wrap}
.tab{background:#1b293d;color:#a9b6c8;border:1px solid #40516a;
padding:12px 20px;border-radius:7px;cursor:pointer;font-size:14px}
.tab.active{background:#245b83;color:#fff;border-color:#398bc4}
.cards{display:grid;grid-template-columns:repeat(4,minmax(130px,1fr));gap:14px}
.card{background:#1b293d;border:1px solid #2b3b52;border-radius:9px;padding:18px}
.card small{color:#a9b6c8}
.number{font-size:30px;font-weight:bold;margin-top:10px}
.green{color:#43d69a}.red{color:#ff6978}.yellow{color:#ffc45c}
.toolbar{display:flex;gap:12px;margin:24px 0 14px;flex-wrap:wrap}
input,select{background:#1b293d;color:#fff;border:1px solid #40516a;
padding:11px;border-radius:6px;font-size:14px}
input{min-width:240px;flex:1}
.panel{background:#1b293d;border:1px solid #2b3b52;border-radius:9px;overflow:hidden}
.panel h2{font-size:17px;padding:18px;margin:0}
.tablewrap{overflow-x:auto}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{padding:12px 14px;text-align:left;border-top:1px solid #2b3b52;white-space:nowrap}
th:nth-child(2),td:nth-child(2){
    padding-right:4px;
}

th:nth-child(3),td:nth-child(3){
    padding-left:4px;
}
th{color:#a9b6c8;background:#202f45}
tr:hover{background:#24364e}
.status{font-weight:bold}
.NORMAL{color:#43d69a}
.HIGH_WARNING,.LOW_WARNING{color:#ffc45c}
.HIGH_ALARM,.LOW_ALARM,.SENSOR_UNAVAILABLE{color:#ff6978}
.NOT_AVAILABLE{color:#9eacc0}
footer{color:#8190a5;font-size:12px;margin-top:16px}

.interface-cards{
 display:grid;
 grid-template-columns:repeat(4,minmax(130px,1fr));
 gap:14px;
 margin-bottom:16px;
}
.interface-panel{
 margin-bottom:24px;
}
.iface-status{
 font-weight:bold;
}
.status-up{color:#43d69a}
.status-down{color:#ff6978}
.status-unknown{color:#ffc45c}
.status-other{color:#9eacc0}
.interface-note{
 color:#9eacc0;
 font-size:12px;
 padding:0 18px 12px;
}

@media(max-width:650px){
 main{padding:12px}
 .cards{grid-template-columns:repeat(2,1fr)}
 .tab{flex:1}
}
</style>
</head>
<body>
<header>
<h1>Stargate Backbone Optical Monitoring</h1>
<div class="sub" id="deviceInfo">Loading device...</div>
</header>
<main>

<div class="tabs">
<button class="tab" id="tabCore1"
 onclick="selectDevice('backbone-core-1')">
Backbone-Core-1
</button>
<button class="tab" id="tabCore2"
 onclick="selectDevice('backbone-core-2')">
Backbone-Core-2
</button>
<button class="tab active" id="tabCore3"
 onclick="selectDevice('backbone-core-3-100g')">
Backbone-Core-3-100G
</button>
<button class="tab" id="tabFelicity1"
 onclick="selectDevice('backbone-felicity-1')">
Backbone-Felicity-1
</button>
<button class="tab" id="tabCoreUpstream"
 onclick="selectDevice('core-upstream')">
Core-Upstream
</button>
<button class="tab" id="tabPanthapath"
 onclick="selectDevice('panthapath-nx9k-100g')">
Panthapath-NX9k-100G
</button>
<button class="tab" id="tabCRS317"
 onclick="selectDevice('backbone-core-crs-317-scl')">
Backbone-Core-CRS-317-SCL
</button>
</div>


<div class="panel interface-panel">
<h2>Network Interface Monitoring</h2>
<div class="interface-cards">

<div class="card">
<small>Total Interfaces</small>
<div class="number" id="interfaceTotal">-</div>
</div>

<div class="card">
<small>Operational UP</small>
<div class="number green" id="interfaceUp">-</div>
</div>

<div class="card">
<small>Operational DOWN</small>
<div class="number red" id="interfaceDown">-</div>
</div>

<div class="card">
<small>Administratively DOWN</small>
<div class="number yellow" id="interfaceAdminDown">-</div>
</div>

</div>

<div class="interface-note">
Interface and optical readings are combined below.
Refresh: 60 seconds · Interface update:
<span id="interfaceUpdated">-</span>
</div>
</div>

<div class="cards">
<div class="card"><small>Total sensors</small><div class="number" id="total">-</div></div>
<div class="card"><small>Normal</small><div class="number green" id="normal">-</div></div>
<div class="card"><small>Alarms</small><div class="number red" id="alarms">-</div></div>
<div class="card"><small>Warnings</small><div class="number yellow" id="warnings">-</div></div>
</div>

<div class="toolbar">
<input id="search" placeholder="Search interface or sensor..." oninput="render()">
<select id="filter" onchange="render()">
<option value="ALL">All statuses</option>
<option value="NORMAL">Normal</option>
<option value="HIGH_ALARM">High alarm</option>
<option value="LOW_ALARM">Low alarm</option>
<option value="HIGH_WARNING">High warning</option>
<option value="LOW_WARNING">Low warning</option>
<option value="NOT_AVAILABLE">Unavailable</option>
<option value="SENSOR_UNAVAILABLE">Sensor unavailable</option>
</select>
</div>

<div class="panel">
<h2>Transceiver sensor readings</h2>
<div class="tablewrap">
<table>
<thead><tr>
<th>Interface</th>
<th>Description</th>
<th>Transceiver</th>
<th>Admin Status</th>
<th>Op. Status</th>
<th>Sensor</th>
<th>Status</th><th>Reading</th>

<th>Low Alarm</th>
<th>Low Warning</th>
<th>Hi Warning</th>
<th>Hi Alarm</th>
</tr></thead>
<tbody id="rows"><tr><td colspan="12">Loading...</td></tr></tbody>
</table>
</div>
</div>

<footer>
Auto-refresh: 60 seconds · Last update:
<span id="updated">-</span>
</footer>
</main>

<script>
let sensors = [];
let currentDevice = "backbone-core-3-100g";
let requestNumber = 0;

function fmt(v,u){
 if(v===null || v===undefined) return "N/A";
 return Number(v).toFixed(3)+" "+u;
}

function el(tag,cls,txt){
 const e=document.createElement(tag);
 if(cls)e.className=cls;
 e.textContent=txt;
 return e;
}

function selectDevice(device){
 if(device===currentDevice)return;

 currentDevice=device;
 document.getElementById("tabCore1").classList.toggle(
   "active",device==="backbone-core-1");
 document.getElementById("tabCore2").classList.toggle(
   "active",device==="backbone-core-2");
 document.getElementById("tabCore3").classList.toggle(
   "active",device==="backbone-core-3-100g");
 document.getElementById("tabFelicity1").classList.toggle(
   "active",device==="backbone-felicity-1");
 document.getElementById("tabCoreUpstream").classList.toggle(
   "active",device==="core-upstream");
 document.getElementById("tabPanthapath").classList.toggle(
   "active",device==="panthapath-nx9k-100g");
 document.getElementById("tabCRS317").classList.toggle(
   "active",device==="backbone-core-crs-317-scl");

 document.getElementById("rows").innerHTML=
   '<tr><td colspan="12">Loading...</td></tr>';

 refresh();
 refreshInterfaces();
}

let interfaces = [];
let interfaceRequestNumber = 0;

function interfaceStatusClass(status){
 const value=(status || "UNKNOWN").toUpperCase();

 if(value==="UP")return "status-up";
 if(value==="DOWN")return "status-down";
 if(value==="UNKNOWN")return "status-unknown";

 return "status-other";
}

function render(){
 const q=document.getElementById("search").value.toLowerCase();
 const f=document.getElementById("filter").value;
 const body=document.getElementById("rows");

 body.replaceChildren();

 const sensorMap=new Map();

 for(const sensor of sensors){
   const key=(sensor.interface || "").trim().toLowerCase();

   if(!key)continue;

   if(!sensorMap.has(key))sensorMap.set(key,[]);
   sensorMap.get(key).push(sensor);
 }

 const usedSensors=new Set();

 function addRow(iface,sensor){
   if(f!=="ALL" && (!sensor || sensor.state!==f))return;

   const interfaceName=
     (iface && iface.name) || (sensor && sensor.interface) || "—";

   const description=
     (sensor && sensor.description) ||
     (iface && iface.description) || "—";

   const transceiver=
     (sensor && (sensor.transceiver_type || sensor.transceiver)) ||
     (iface && (iface.transceiver_type || iface.transceiver)) ||
     "N/A";

   const admin=(iface && iface.admin_status) || "N/A";
   const oper=(iface && iface.oper_status) || "N/A";

   const sensorName=
     sensor ? (sensor.sensor || sensor.name || "N/A") : "N/A";

   const reading=
     sensor ? fmt(sensor.value,sensor.unit) : "N/A";

   const state=
     sensor
       ? (sensor.state || "NOT_AVAILABLE").replaceAll("_"," ")
       : ((iface && iface.oper_status==="DOWN")
           ? "LINK DOWN" : "NOT AVAILABLE");

   const searchable=[
     interfaceName,description,transceiver,admin,oper,
     sensorName,reading,state
   ].join(" ").toLowerCase();

   if(q && !searchable.includes(q))return;

   const tr=document.createElement("tr");

   tr.appendChild(el("td","",interfaceName));
   tr.appendChild(el("td","",description));
   tr.appendChild(el("td","",transceiver));

   tr.appendChild(el(
     "td",
     "iface-status "+interfaceStatusClass(admin),
     admin
   ));

   tr.appendChild(el(
     "td",
     "iface-status "+interfaceStatusClass(oper),
     oper
   ));

   tr.appendChild(el("td","",sensorName));

   tr.appendChild(el(
     "td",
     sensor ? "status "+(sensor.state || "NOT_AVAILABLE")
            : "status status-unknown",
     state
   ));

   tr.appendChild(el("td","",reading));

   const thresholds=(sensor && sensor.thresholds) || {};

   for(const key of [
     "low_alarm","low_warning","high_warning","high_alarm"
   ]){
     const t=thresholds[key];

     tr.appendChild(el(
       "td",
       "",
       t ? fmt(t.value,sensor.unit) : "—"
     ));
   }

   body.appendChild(tr);
 }

 // First display all physical interfaces and their matching sensors.
 for(const iface of interfaces){
   const key=(iface.name || "").trim().toLowerCase();
   const matches=sensorMap.get(key) || [];

   if(matches.length){
     for(const sensor of matches){
       usedSensors.add(sensor);
       addRow(iface,sensor);
     }
   }else{
     addRow(iface,null);
   }
 }

 // Also preserve optical records that have no matching interface record.
 for(const sensor of sensors){
   if(!usedSensors.has(sensor)){
     addRow(null,sensor);
   }
 }

 if(!body.children.length){
   const tr=document.createElement("tr");
   const td=el("td","","No matching interface or sensor records");
   td.colSpan=12;
   tr.appendChild(td);
   body.appendChild(tr);
 }
}

async function refreshInterfaces(){
 const thisRequest=++interfaceRequestNumber;
 const device=currentDevice;

 try{
   const response=await fetch(
     "/api/interfaces?device="+encodeURIComponent(device),
     {cache:"no-store"}
   );

   if(!response.ok)throw new Error("HTTP "+response.status);

   const data=await response.json();

   if(thisRequest!==interfaceRequestNumber ||
      device!==currentDevice)return;

   interfaces=data.interfaces || [];

   const c=data.summary || {};

   document.getElementById("interfaceTotal").textContent=
     c.total ?? interfaces.length;
   document.getElementById("interfaceUp").textContent=c.up ?? "-";
   document.getElementById("interfaceDown").textContent=c.down ?? "-";
   document.getElementById("interfaceAdminDown").textContent=
     c.admin_down ?? "-";

   document.getElementById("interfaceUpdated").textContent=
     new Date().toLocaleString()+
     (data.stale ? " (STALE DATA)" : "")+
     (data.error ? " · "+data.error : "");

   render();

 }catch(e){
   if(thisRequest!==interfaceRequestNumber ||
      device!==currentDevice)return;

   document.getElementById("interfaceUpdated").textContent=
     "API error: "+e.message;

   render();
 }
}

async function refresh(){
 const thisRequest=++requestNumber;
 const device=currentDevice;

 try{
   const response=await fetch(
     "/api/sensors?device="+encodeURIComponent(device),
     {cache:"no-store"}
   );

   if(!response.ok)throw new Error("HTTP "+response.status);

   const data=await response.json();

   // Ignore an older response if the user 
   if(thisRequest!==requestNumber || device!==currentDevice)return;

   sensors=data.sensors;

   const c=data.summary;
   document.getElementById("total").textContent=c.total;
   document.getElementById("normal").textContent=c.normal;
   document.getElementById("alarms").textContent=c.alarms;
   document.getElementById("warnings").textContent=c.warnings;

   document.getElementById("deviceInfo").textContent=
     data.device.name+" · "+data.device.ip+" · Live DOM monitoring";

   document.getElementById("updated").textContent=
     new Date().toLocaleString();

   render();

 }catch(e){
   if(thisRequest!==requestNumber)return;
   document.getElementById("updated").textContent=
     "API error: "+e.message;
 }
}

refresh();
refreshInterfaces();

setInterval(()=>{
 refresh();
 refreshInterfaces();
},60000);
</script>
</body>
</html>"""


# Cache interface descriptions separately for each switch.
SNMP_CACHE = {}

def get_interface_map(device):
    now = time.monotonic()
    cached = SNMP_CACHE.get(device)

    if cached and cached[0] > now:
        return cached[1]

    config = DEVICES[device]
    env = os.environ.copy()
    env["SNMPCONFPATH"] = config["snmp_config"]

    columns = {
        "ifName": "1.3.6.1.2.1.31.1.1.1.1",
        "ifAlias": "1.3.6.1.2.1.31.1.1.1.18"
    }

    values = {"ifName": {}, "ifAlias": {}}

    try:
        for column, oid in columns.items():
            command = [
                "snmpwalk", "-v2c", "-t", "2", "-r", "1",
                "-On", config["ip"], oid
            ]

            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=7,
                env=env,
                check=True
            )

            pattern = re.compile(
                r"^\." + re.escape(oid) +
                r"\.(\d+)\s+=\s+STRING:\s?(.*)$"
            )

            for line in result.stdout.splitlines():
                match = pattern.match(line.strip())
                if match:
                    index = match.group(1)
                    value = match.group(2).strip()

                    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
                        value = value[1:-1]

                    values[column][index] = value

        interface_map = {
            name: values["ifAlias"].get(index, "")
            for index, name in values["ifName"].items()
            if (
                name.startswith("Ethernet")
                or (
                    device == "backbone-core-crs-317-scl"
                    and (
                        re.match(r"^sfp-sfpplus[0-9]+(?:-.+)?$", name)
                        or re.match(r"^ether[0-9]+$", name)
                    )
                )
            )
        }

        SNMP_CACHE[device] = (now + 60, interface_map)
        return interface_map

    except (OSError, subprocess.SubprocessError):
        # Keep the last known map if SNMP is temporarily unavailable.
        previous = cached[1] if cached else {}
        SNMP_CACHE[device] = (now + 30, previous)
        return previous


def classify(name, value, status, thresholds, device):
    if str(status).strip().lower() not in ("1", "ok"):
        return "SENSOR_UNAVAILABLE"

    # Preserve the existing switch-specific CLI-confirmed exception.
    if (device == "backbone-core-3-100g" and
            name == "Ethernet1/4 Lane 1 Transceiver Receive Power Sensor"):
        return "NOT_AVAILABLE"

    if value is None:
        return "NOT_AVAILABLE"

    checks = [
        ("high_alarm", "HIGH_ALARM", lambda v, x: v > x),
        ("low_alarm", "LOW_ALARM", lambda v, x: v < x),
        ("high_warning", "HIGH_WARNING", lambda v, x: v > x),
        ("low_warning", "LOW_WARNING", lambda v, x: v < x),
    ]

    for key, state, compare in checks:
        threshold = thresholds.get(key)
        if not threshold or threshold.get("notification_id") != 1:
            continue

        limit = threshold.get("value")
        if limit is not None and compare(value, limit):
            return state

    return "NORMAL"


def get_sensors(device):
    if device not in DEVICES:
        raise ValueError("Unknown device")

    config = DEVICES[device]
    con = sqlite3.connect(DB, timeout=10)
    con.row_factory = sqlite3.Row

    try:
        if config["prefix"]:
            rows = con.execute("""
                SELECT s.sensor_index, s.name, s.sensor_type,
                       s.thresholds, r.value, r.sensor_status, r.timestamp
                FROM sensors s
                JOIN readings r ON r.sensor_index=s.sensor_index
                WHERE s.sensor_index LIKE ?
                  AND r.id=(
                    SELECT MAX(id) FROM readings
                    WHERE sensor_index=s.sensor_index
                  )
                ORDER BY s.name
            """, (config["prefix"] + "%",)).fetchall()
        else:
            rows = con.execute("""
                SELECT s.sensor_index, s.name, s.sensor_type,
                       s.thresholds, r.value, r.sensor_status, r.timestamp
                FROM sensors s
                JOIN readings r ON r.sensor_index=s.sensor_index
                WHERE s.sensor_index NOT LIKE 'backbone-core-1:%'
                  AND s.sensor_index NOT LIKE 'backbone-core-2:%'
                  AND s.sensor_index NOT LIKE 'backbone-felicity-1:%'
                  AND s.sensor_index NOT LIKE 'core-upstream:%'
                  AND s.sensor_index NOT LIKE 'panthapath-nx9k-100g:%'
                  AND s.sensor_index NOT LIKE 'backbone-core-crs-317-scl:%'
                  AND r.id=(
                    SELECT MAX(id) FROM readings
                    WHERE sensor_index=s.sensor_index
                  )
                ORDER BY s.name
            """).fetchall()
    finally:
        con.close()

    interface_map = get_interface_map(device)

    result = []
    counts = {
        "NORMAL": 0, "HIGH_ALARM": 0, "LOW_ALARM": 0,
        "HIGH_WARNING": 0, "LOW_WARNING": 0,
        "NOT_AVAILABLE": 0, "SENSOR_UNAVAILABLE": 0
    }

    units = {
        "dBm": "dBm",
        "celsius": "°C",
        "voltsDC": "V",
        "amperes": "A"
    }

    for row in rows:
        try:
            thresholds = json.loads(row["thresholds"] or "{}")
        except (ValueError, TypeError):
            thresholds = {}

        value = row["value"]
        state = classify(
            row["name"], value, row["sensor_status"],
            thresholds, device
        )
        counts[state] = counts.get(state, 0) + 1

        if device == "backbone-core-crs-317-scl":
            match = re.match(
                r"^(sfp-sfpplus[0-9]+(?:-[^\s]+)?)(?:\s+(.*))?$",
                row["name"]
            )
            if match:
                interface = match.group(1)
                sensor_label = (match.group(2) or "").strip() or row["name"]
                description = interface_map.get(interface, "")
            else:
                interface = ""
                sensor_label = row["name"]
                description = ""
        else:
            match = re.match(
                r"^(Ethernet\d+/\d+)(?:\s+Lane\s+(\d+))?\s*(.*)$",
                row["name"]
            )

            if match:
                interface = match.group(1)
                lane = match.group(2)
                sensor_label = match.group(3).strip()
                if lane:
                    sensor_label = "Lane " + lane + " " + sensor_label
                description = interface_map.get(interface, "")
            else:
                interface = ""
                sensor_label = row["name"]
                description = ""

        result.append({
            "index": row["sensor_index"],
            "name": row["name"],
            "interface": interface,
            "description": description,
            "sensor": sensor_label,
            "type": row["sensor_type"],
            "unit": units.get(row["sensor_type"], row["sensor_type"]),
            "value": value,
            "state": state,
            "thresholds": thresholds,
            "timestamp": row["timestamp"]
        })

    summary = {
        "total": len(result),
        "normal": counts["NORMAL"],
        "alarms": counts["HIGH_ALARM"] + counts["LOW_ALARM"],
        "warnings": counts["HIGH_WARNING"] + counts["LOW_WARNING"],
        "unavailable": (
            counts["NOT_AVAILABLE"] + counts["SENSOR_UNAVAILABLE"]
        )
    }

    return {
        "device": {
            "id": device,
            "name": config["name"],
            "ip": config["ip"]
        },
        "summary": summary,
        "sensors": result
    }



# Independent, cached ENTITY-MIB transceiver model mapping.
TRANSCEIVER_CACHE = {}

def get_transceiver_map(device):
    """
    Return {ifIndex: transceiver_model} using:
      entPhysicalModelName
      entPhysicalContainedIn
      entAliasMappingIdentifier
    """
    now = time.monotonic()
    cached = TRANSCEIVER_CACHE.get(device)

    if cached and cached["expires"] > now:
        return cached["data"]

    config = DEVICES[device]
    env = os.environ.copy()
    env["SNMPCONFPATH"] = config["snmp_config"]

    oids = {
        "model": "1.3.6.1.2.1.47.1.1.1.1.13",
        "parent": "1.3.6.1.2.1.47.1.1.1.1.4",
        "alias": "1.3.6.1.2.1.47.1.3.2.1.2"
    }

    models = {}
    parents = {}
    physical_to_ifindex = {}

    try:
        for key, oid in oids.items():
            command = [
                "snmpwalk", "-v2c", "-t", "2", "-r", "1",
                "-On", config["ip"], oid
            ]

            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=10,
                env=env,
                check=True
            )

            if key == "model":
                pattern = re.compile(
                    r"^\." + re.escape(oid) +
                    r"\.(\d+)\s+=\s+STRING:\s*(.*)$"
                )

                for line in result.stdout.splitlines():
                    match = pattern.match(line.strip())
                    if match:
                        physical_index, model = match.groups()
                        model = model.strip().strip('"')

                        if (
                            model
                            and model.lower() not in (
                                "unknown",
                                "not applicable",
                                "linecard-port",
                                "moduleslot"
                            )
                            and (
                                model.upper().startswith("SFP-")
                                or model.upper().startswith("QSFP-")
                                or model.upper().startswith("BIDI-")
                            )
                        ):
                            models[physical_index] = model

            elif key == "parent":
                pattern = re.compile(
                    r"^\." + re.escape(oid) +
                    r"\.(\d+)\s+=\s+INTEGER:\s*(-?\d+)"
                )

                for line in result.stdout.splitlines():
                    match = pattern.match(line.strip())
                    if match:
                        physical_index, parent_index = match.groups()
                        parents[physical_index] = parent_index

            elif key == "alias":
                pattern = re.compile(
                    r"^\." + re.escape(oid) +
                    r"\.(\d+)\.(\d+)\s+=\s+OID:\s*(.*)$"
                )

                for line in result.stdout.splitlines():
                    match = pattern.match(line.strip())
                    if not match:
                        continue

                    physical_index, alias_number, alias_oid = match.groups()

                    # The final OID component is the interface index.
                    index_match = re.search(
                        r"\.(\d+)\s*$", alias_oid.strip()
                    )

                    if index_match:
                        physical_to_ifindex[physical_index] = (
                            index_match.group(1)
                        )

        # Follow the ENTITY-MIB containment hierarchy from each
        # transceiver until an entity mapped to an interface is found.
        interface_models = {}

        for physical_index, model in models.items():
            current = physical_index
            visited = set()

            for depth in range(16):
                if current in visited:
                    break

                visited.add(current)

                if current in physical_to_ifindex:
                    ifindex = physical_to_ifindex[current]
                    interface_models.setdefault(ifindex, model)
                    break

                parent = parents.get(current)

                if not parent or parent in ("0", current):
                    break

                current = parent

        TRANSCEIVER_CACHE[device] = {
            "expires": now + 300,
            "data": interface_models
        }

        return interface_models

    except (OSError, subprocess.SubprocessError):
        # ENTITY-MIB failure must not interrupt interface monitoring.
        previous = cached["data"] if cached else {}
        TRANSCEIVER_CACHE[device] = {
            "expires": now + 60,
            "data": previous
        }
        return previous


# Independent interface operational-status monitoring.
INTERFACE_CACHE = {}

def get_interface_status(device):
    if device not in DEVICES:
        raise ValueError("Unknown device")

    now = time.monotonic()
    cached = INTERFACE_CACHE.get(device)

    if cached and cached["expires"] > now:
        return cached["data"]

    config = DEVICES[device]
    env = os.environ.copy()
    env["SNMPCONFPATH"] = config["snmp_config"]

    columns = {
        "name": "1.3.6.1.2.1.31.1.1.1.1",
        "description": "1.3.6.1.2.1.2.2.1.2",
        "alias": "1.3.6.1.2.1.31.1.1.1.18",
        "admin": "1.3.6.1.2.1.2.2.1.7",
        "oper": "1.3.6.1.2.1.2.2.1.8"
    }

    values = {key: {} for key in columns}

    transceiver_map = (
        {} if device == "backbone-core-crs-317-scl"
        else get_transceiver_map(device)
    )

    try:
        for key, oid in columns.items():
            command = [
                "snmpwalk", "-v2c", "-t", "2", "-r", "1",
                "-On", config["ip"], oid
            ]

            result = subprocess.run(
                command,
                capture_output=True,
                text=True,
                timeout=7,
                env=env,
                check=True
            )

            pattern = re.compile(
                r"^\." + re.escape(oid) +
                r"\.(\d+)\s+=\s+[^:]+:\s*(.*)$"
            )

            for line in result.stdout.splitlines():
                match = pattern.match(line.strip())
                if match:
                    index, value = match.groups()
                    value = value.strip().strip('"')

                    # Normalize SNMP INTEGER enums such as up(1).
                    enum_match = re.search(r"\((\d+)\)\s*$", value)
                    if enum_match and key in ("admin", "oper"):
                        value = enum_match.group(1)

                    values[key][index] = value

        interfaces = []

        for index, name in values["name"].items():
            if device == "backbone-core-crs-317-scl":
                if not (
                    re.match(r"^sfp-sfpplus[0-9]+(?:-.+)?$", name)
                    or re.match(r"^ether[0-9]+$", name)
                ):
                    continue
            elif not name.startswith("Ethernet"):
                continue

            admin = values["admin"].get(index)
            oper = values["oper"].get(index)

            admin_map = {
                "1": "UP",
                "2": "DOWN",
                "3": "TESTING"
            }

            oper_map = {
                "1": "UP",
                "2": "DOWN",
                "3": "TESTING",
                "4": "UNKNOWN",
                "5": "DORMANT",
                "6": "NOT_PRESENT",
                "7": "LOWER_LAYER_DOWN"
            }

            interfaces.append({
                "index": index,
                "name": name,
                "description": (
                    values["alias"].get(index)
                    or values["description"].get(index, "")
                ),
                "transceiver_type": transceiver_map.get(index, "N/A"),
                "admin_status": admin_map.get(admin, "UNKNOWN"),
                "oper_status": oper_map.get(oper, "UNKNOWN")
            })

        interfaces.sort(
            key=lambda item: (
                item["name"].split("/")[0],
                [int(x) if x.isdigit() else x
                 for x in re.split(r"(\d+)", item["name"])]
            )
        )

        summary = {
            "total": len(interfaces),
            "up": sum(
                1 for i in interfaces if i["oper_status"] == "UP"
            ),
            "down": sum(
                1 for i in interfaces if i["oper_status"] == "DOWN"
            ),
            "admin_down": sum(
                1 for i in interfaces if i["admin_status"] == "DOWN"
            ),
            "unknown": sum(
                1 for i in interfaces if i["oper_status"] == "UNKNOWN"
            )
        }

        data = {
            "device": {
                "id": device,
                "name": config["name"],
                "ip": config["ip"]
            },
            "summary": summary,
            "interfaces": interfaces,
            "updated": time.time(),
            "error": None
        }

        INTERFACE_CACHE[device] = {
            "expires": now + 60,
            "data": data
        }

        return data

    except (OSError, subprocess.SubprocessError) as exc:
        if cached:
            previous = dict(cached["data"])
            previous["error"] = str(exc)
            previous["stale"] = True
            return previous

        raise RuntimeError("Interface SNMP collection failed: " + str(exc))


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/":
            body = HTML.encode("utf-8")
            content_type = "text/html; charset=utf-8"

        elif path == "/api/sensors":
            try:
                params = parse_qs(parsed.query)
                device = params.get(
                    "device", ["backbone-core-3-100g"]
                )[0].lower()

                data = get_sensors(device)
                body = json.dumps(
                    data, allow_nan=False
                ).encode("utf-8")
                content_type = "application/json; charset=utf-8"

            except ValueError as exc:
                body = json.dumps(
                    {"error": str(exc)}
                ).encode("utf-8")
                self.send_response(400)
                self.send_header(
                    "Content-Type", "application/json; charset=utf-8"
                )
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

            except Exception as exc:
                body = json.dumps(
                    {"error": str(exc)}
                ).encode("utf-8")
                self.send_response(500)
                self.send_header(
                    "Content-Type", "application/json; charset=utf-8"
                )
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return

        elif path == "/api/interfaces":
            try:
                params = parse_qs(parsed.query)
                device = params.get(
                    "device", ["backbone-core-3-100g"]
                )[0].lower()

                data = get_interface_status(device)
                body = json.dumps(
                    data, allow_nan=False
                ).encode("utf-8")
                content_type = "application/json; charset=utf-8"

            except ValueError as exc:
                body = json.dumps(
                    {"error": str(exc)}
                ).encode("utf-8")
                self.send_response(400)
                self.send_header(
                    "Content-Type", "application/json; charset=utf-8"
                )
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                return

            except Exception as exc:
                body = json.dumps(
                    {"error": str(exc)}
                ).encode("utf-8")
                self.send_response(500)
                self.send_header(
                    "Content-Type", "application/json; charset=utf-8"
                )
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)
                return

        else:
            self.send_error(404)
            return

        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        print("%s - %s" % (
            self.address_string(), fmt % args
        ))


if __name__ == "__main__":
    print("Nexus dashboard listening on http://%s:%s" % (HOST, PORT))
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
