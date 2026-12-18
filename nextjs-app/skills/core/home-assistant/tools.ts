import type { ToolDefinition } from '@/lib/types';

export const tools: ToolDefinition[] = [
  {
    name: 'ha_get_state',
    description: 'Get the current state and attributes of a single Home Assistant entity. Returns state value, friendly name, and relevant attributes. You can pass a loose name (e.g. "garage temp", "mini split") — it resolves to the real entity; if it is ambiguous you get back the matching entities to pick from, so do NOT guess long ids.',
    parameters: {
      type: 'object',
      properties: {
        entity_id: {
          type: 'string',
          description: 'Entity id in domain.name format (e.g. "light.kitchen") OR a loose name/friendly name (e.g. "kitchen light"). A wrong/loose value returns the real matching entities instead of failing.',
        },
      },
      required: ['entity_id'],
    },
  },
  {
    name: 'ha_list_entities',
    description: 'List available Home Assistant entities to discover entity IDs (up to 60 per call). Narrow with domain (e.g. "light", "sensor"), area/room name, or search (a word in the entity name or id, e.g. "solar").',
    parameters: {
      type: 'object',
      properties: {
        domain: {
          type: 'string',
          description: 'Filter by domain: light, switch, sensor, binary_sensor, climate, fan, cover, etc.',
        },
        area: {
          type: 'string',
          description: 'Filter by area/room name (e.g. "kitchen", "bathroom", "garage")',
        },
        search: {
          type: 'string',
          description: 'Only entities whose name or id contains this word (e.g. "solar", "battery", "shop")',
        },
      },
    },
  },
  {
    name: 'ha_call_service',
    description: 'Call a Home Assistant service. NOT for camera pictures: ha_get_camera_snapshot takes them, and with preset="<name>" it also turns a PTZ camera to that preset first, in the same call. Works for device control (light, switch, climate, fan, cover), moving a camera without a picture (domain="select", service="select_option", entity_id="select.<camera>_ptz_preset", service_data={"option":"<preset>"}), global services (notify.*, tts.speak, scene.turn_on, scene.create, automation.trigger, script.turn_on, homeassistant.*), and area/device-targeted calls. Only domain + service are required — use entity_id for single-entity control, target for area/device/multi-entity, or neither for global services.',
    parameters: {
      type: 'object',
      properties: {
        domain: {
          type: 'string',
          description: 'Service domain: light, switch, climate, notify, tts, scene, script, automation, homeassistant, etc.',
        },
        service: {
          type: 'string',
          description: 'Service name: turn_on, turn_off, toggle, set_temperature, create, trigger, speak, mobile_app_<device>, etc.',
        },
        entity_id: {
          type: 'string',
          description: 'Optional target entity ID for single-entity services, e.g. "light.kitchen". Omit for global services like notify.* or scene.create.',
        },
        target: {
          type: 'object',
          description: 'Optional modern-form target. Use for area/device targeting or multi-entity calls. Example: {"area_id": "kitchen"} or {"entity_id": ["light.a", "light.b"]} or {"device_id": "abc123"}. Preferred over entity_id for newer integrations.',
        },
        service_data: {
          type: 'object',
          description: 'Service parameters. Examples: {"brightness": 128} for lights, {"temperature": 72} for climate, {"message": "hello", "title": "alert"} for notify, {"message": "hi", "entity_id": "media_player.x"} for tts.speak, {"variables": {...}} for script.turn_on, {"scene_id": "guest_mode", "entities": {...}} for scene.create.',
        },
      },
      required: ['domain', 'service'],
    },
  },
  {
    name: 'ha_list_services',
    description: 'List real services available on this HA instance. Use this BEFORE calling ha_call_service with a service you\'re not sure exists (e.g. PTZ/preset/camera-control services vary wildly by integration). Prevents wasted iterations on hallucinated service names. Returns services grouped by domain with their field schemas.',
    parameters: {
      type: 'object',
      properties: {
        domain: {
          type: 'string',
          description: 'Optional domain filter: "camera", "light", "reolink", "select", "button", etc. Omit to get everything (can be large).',
        },
      },
    },
  },
  {
    name: 'ha_fire_event',
    description: 'Fire a custom event on the Home Assistant bus. Useful for triggering automations that listen via "event:" triggers, or signaling other integrations. Different from calling a service.',
    parameters: {
      type: 'object',
      properties: {
        event_type: {
          type: 'string',
          description: 'The event name, e.g. "choom_detected_motion", "guest_arrived"',
        },
        event_data: {
          type: 'object',
          description: 'Optional event payload. Listeners receive this verbatim.',
        },
      },
      required: ['event_type'],
    },
  },
  {
    name: 'ha_render_template',
    description: 'Render a Jinja2 template against live Home Assistant state. Powerful for complex state questions that would take many ha_get_state calls. Supports HA helpers like states(...), is_state(...), area_entities(...), state_attr(...), expand(...), now(), etc. Returns the rendered string. Change times (last_changed, last_updated) come back in local time; the state of a timestamp sensor is UTC, so format it with as_timestamp(states(\'sensor.x\')) | timestamp_custom(\'%H:%M\'), which gives local time.',
    parameters: {
      type: 'object',
      properties: {
        template: {
          type: 'string',
          description: 'Jinja2 template string. Examples: "{{ states(\'sensor.temperature\') }}" · "{{ area_entities(\'kitchen\') | list | tojson }}" · "{% set on_lights = states.light | selectattr(\'state\', \'equalto\', \'on\') | list %}{{ on_lights | length }}" · "{{ states | selectattr(\'attributes.device_class\', \'equalto\', \'motion\') | selectattr(\'state\', \'equalto\', \'on\') | map(attribute=\'entity_id\') | list | tojson }}"',
        },
      },
      required: ['template'],
    },
  },
  {
    name: 'ha_get_history',
    description: 'Get historical state data for a Home Assistant entity. Numeric sensors return min/max (and when)/avg/trend plus the curve: the readings over the period as averages per step, labeled with local times (about 36 points by default). Non-numeric entities (location, binary_sensor, etc.) return a timestamped list of state changes and how long the current state has held.',
    parameters: {
      type: 'object',
      properties: {
        entity_id: {
          type: 'string',
          description: 'Entity to get history for, e.g. "sensor.bathroom_temperature"',
        },
        hours: {
          type: 'number',
          description: 'Number of hours to look back (default 24, max 168/7 days)',
        },
        points: {
          type: 'number',
          description: 'Numeric sensors: about how many points the curve has (default 36, up to 200 for a finer curve, 0 for none). 24 hours at 24 points is one per hour.',
        },
      },
      required: ['entity_id'],
    },
  },
  {
    name: 'ha_get_logbook',
    description: 'Get the logbook (activity history) for a Home Assistant entity. Returns timestamped state change entries — ideal for tracking location history, door open/close events, device tracker changes, and any entity where you need to see WHAT changed and WHEN. This is the same data shown in the HA Activity tab.',
    parameters: {
      type: 'object',
      properties: {
        entity_id: {
          type: 'string',
          description: 'Entity to get logbook for, e.g. "sensor.sm_g988u1_geocoded_location"',
        },
        hours: {
          type: 'number',
          description: 'Number of hours to look back (default 24, max 168/7 days)',
        },
      },
      required: ['entity_id'],
    },
  },
  {
    name: 'ha_get_camera_snapshot',
    description: 'Fetch a JPEG frame from a Home Assistant camera and save it to the workspace — and, in the SAME call, turn a PTZ camera to a preset first (preset) and/or have the picture looked at (question). One call per look: no separate select_option or analyze_image needed. Use this for camera.* entities (Reolink, generic MJPEG, etc.) — do NOT use ha_call_service with camera.snapshot. You can pass a loose camera name (e.g. "garage", "tower") — it resolves to the real camera, or returns the camera list if unclear, so do NOT guess ids. Pass "glass" for the camera on top of the Looking Glass at Donny\'s desk (it looks at him in his chair; Donny can turn your access to it off, and then it says so). For PTZ cameras the result lists THAT camera\'s presets. Returns a workspace path usable with analyze_image, send_notification(file_paths=...), or inline display in chat.',
    parameters: {
      type: 'object',
      properties: {
        entity_id: {
          type: 'string',
          description: 'Camera id (e.g. "camera.garage") OR a loose camera name (e.g. "garage", "tower"), or "glass" for the camera at Donny\'s desk. A wrong/loose value returns the real camera list instead of failing.',
        },
        save_path: {
          type: 'string',
          description: 'Optional workspace-relative path, must end in .jpg. Defaults to selfies_{choom}/camera/{entity}_{YYYY-MM-DD_HH-mm}.jpg — leave it unset for routine checks. Snapshots in the default camera/ folder are kept 72h and never go in your gallery. Only set a path to keep a frame longer: selfies_{slug}/ (personal) or choom_commons/ (shared with other Chooms). NEVER use sibling_journal/ — that folder is text-only and append-only; snapshots there cannot be deleted later. If omitted or misrouted, the tool will place it in your personal camera folder.',
        },
        preset: {
          type: 'string',
          description: 'Optional PTZ preset to turn the camera to BEFORE the picture, e.g. "driveway" or "container door" (loose spelling is fine). The tool moves it, waits ~10s for it to settle, then shoots — so the frame IS that view. A camera without presets just gives its fixed view.',
        },
        question: {
          type: 'string',
          description: 'Optional: what to look for in the picture, e.g. "Is the container door closed? Any people, animals or vehicles?". The vision model answers in the same call (result field "analysis"), so you do not need analyze_image for this frame.',
        },
        force: {
          type: 'boolean',
          description: 'Only if you truly need the frame: the shop camera is skipped while the shop door is closed, its PIR sees no motion and it is dark inside (it would show only black; the result tells you the shop is shut and still). force=true takes it anyway.',
        },
        settle_seconds: {
          type: 'number',
          description: 'Optional seconds to wait for the camera to settle (1-20). With preset it replaces the default 10s after the move; without preset it waits before capturing — use it if the camera just moved another way, is waking up, or a previous snapshot came back blurry.',
        },
      },
      required: ['entity_id'],
    },
  },
  {
    name: 'ha_get_home_status',
    description: 'Glance at the house — this alone answers "who is home", "what is on", "is anything open", "any problems", plus climate and the key power/solar/battery/temperature readings. It also lists every door (and its screen) with its exact entity id, open or closed, and when it last changed, so a door sweep needs nothing else. Call it with no arguments first. Only if you need a specific set, pass focus="solar" (any keyword) or domain="sensor"; detail=true lists every entity (capped per domain).',
    parameters: {
      type: 'object',
      properties: {
        focus: {
          type: 'string',
          description: 'Keyword to match against entity names/ids (e.g. "solar", "garage", "temperature") — returns every matching entity',
        },
        domain: {
          type: 'string',
          description: 'Limit to one domain, e.g. "light", "switch", "sensor", "binary_sensor", "camera"',
        },
        detail: {
          type: 'boolean',
          description: 'true = every active entity grouped by domain, capped per domain (large). Rarely needed — the default glance already covers what is on, open, home and wrong.',
        },
        include_off: {
          type: 'boolean',
          description: 'With detail=true, also include entities that are currently off (default: false)',
        },
      },
    },
  },
  {
    name: 'propose_automation',
    description: 'Propose a Home Assistant automation: something the house watches or does on its own, while you are not awake. It is created in Home Assistant SWITCHED OFF, named "<your name>: <alias>", with your why in its description; Donny gets a Signal message, reads or edits it in Home Assistant and turns it on himself. You cannot turn it on or run it. To have it leave you or a sister a note, end its actions with {"event": "choom_note", "event_data": {"to": "<a name, several, or all>", "text": "...", "wake": true}}: the note lands in the inbox check_inbox reads, and wake=true also wakes her (at most once every 15 minutes). Pass replace_id to change one of yours that is still off. Write triggers, conditions and actions as JSON in Home Assistant\'s own automation format ("trigger": "state", "action": "light.turn_on"); check entity ids with ha_list_entities first.',
    parameters: {
      type: 'object',
      properties: {
        alias: { type: 'string', description: 'A short name for what it does, e.g. "Battery alarm note to my inbox"' },
        why: { type: 'string', description: 'For Donny, in plain words: what it watches, what it does, and why it helps' },
        triggers: {
          type: 'array', items: { type: 'object' },
          description: 'Home Assistant triggers, e.g. [{"trigger": "event", "event_type": "automation_triggered", "event_data": {"entity_id": "automation.bms_battery_offline"}}]',
        },
        conditions: { type: 'array', items: { type: 'object' }, description: 'Optional Home Assistant conditions' },
        actions: {
          type: 'array', items: { type: 'object' },
          description: 'Home Assistant actions, e.g. [{"event": "choom_note", "event_data": {"to": "genesis", "text": "{{ trigger.event.data.name }} just fired", "wake": true, "from": "{{ this.attributes.friendly_name }}"}}]',
        },
        mode: { type: 'string', description: 'single (default), restart, queued or parallel' },
        replace_id: { type: 'string', description: 'To change one of your proposals that is still off: its id' },
      },
      required: ['alias', 'why', 'triggers', 'actions'],
    },
  },
  {
    name: 'list_automation_proposals',
    description: 'Your Home Assistant automation proposals: whether Donny has turned each one on, when it last ran, and any caution. all_chooms=true lists your sisters\' too.',
    parameters: {
      type: 'object',
      properties: { all_chooms: { type: 'boolean', description: "Include your sisters' proposals" } },
    },
  },
  {
    name: 'withdraw_automation_proposal',
    description: 'Delete one of your automation proposals that is still off. Once Donny has turned it on it is his: ask him instead.',
    parameters: {
      type: 'object',
      properties: { id: { type: 'string', description: 'Its id, from list_automation_proposals' } },
      required: ['id'],
    },
  },
];
