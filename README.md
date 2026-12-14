Hello, thank you for downloading and using this integration. I appreciate the feedback from each of you. I acknowledge that it has some bugs, but unfortunately, I don't have the time to continue improving it.
I hope someone else in the community can continue this project and take it to the level it deserves.

Thank you very much.

# Spritmonitor Integration for Home Assistant 🚗⛽

[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=matbott&repository=home_assistant_Spritmonitor&category=integration)

Integrate your vehicle's fuel consumption, costs, and maintenance data from [Spritmonitor.de](https://www.spritmonitor.de) directly into Home Assistant.

This integration brings a wealth of data to your dashboard, from average consumption to trend analysis and costs, allowing you to create automations and get a complete overview of your car's performance and expenses.

## 🌟 Key Features

* 🔌 **Complete Vehicle Support**: Supports **Combustion** (gasoline, diesel), pure **Electric** (EV), and **Plug-in Hybrid (PHEV)** vehicles.
* 🧠 **Automatic Unit Detection**: Configuration is simpler than ever! The integration automatically detects and uses the units (`km`/`mi`, `L/100km`/`km/L`, etc.) directly from your Spritmonitor profile.
* 🚗⚡️ **Full Plug-in Hybrid (PHEV) Support**: Get a complete picture of your PHEV's performance. When configured as a PHEV, the integration creates **both** the full set of fuel sensors and the full set of electric sensors.
* 📊 **Over 30 Entities**: Provides a comprehensive set of sensors for a detailed analysis of each fuel type.
* 💡 **Calculated Sensors**: Transforms raw data into useful insights, like consumption trends, an eco-driving index, and your real cost per distance.
* 🏆 **Ranking Data**: Compare your vehicle's performance against other similar models on Spritmonitor.
* ⚡ **Charging log**: Opt-in per vehicle. Logs every charge of an EV or PHEV to Spritmonitor by itself, from your wallbox or meter, with no automation needed.
* ⛽ **Refuel form**: A ready-made form for logging a refuel (or a charge) from a dashboard button. Enter the amount (and price); the date, odometer, fuel sort and unit are filled in for you.

## 📥 Installation (HACS)

1.  In HACS, go to **Integrations**.
2.  Click the three dots (menu) and select **"Custom repositories"**.
3.  Paste the repository URL:
    `https://github.com/matbott/home_assistant_Spritmonitor`
4.  Select the category **"Integration"** and click **"Add"**.
5.  Search for **"Spritmonitor"** in HACS, click **"Install"**, and follow the steps.
6.  **Restart Home Assistant** after installation.

## ⚙️ Configuration

1.  Go to **Settings > Devices & Services**.
2.  Click **"Add Integration"** and search for **"Spritmonitor"**.
3.  Fill out the form with your vehicle and API credentials. The configuration is now much simpler:
    * **Vehicle ID**: Your vehicle's ID number from Spritmonitor.
    * **Application Token** and **Bearer Token**.
    * **Vehicle Type**: Select `Combustion`, `Electric`, or `PHEV`. This step is crucial!
    * **Currency**: Enter your desired currency symbol (e.g., `USD`, `€`, `UYU`). Defaults to the currency configured in Home Assistant.
4.  Click **"Submit"**.

**NOTE:** The **Application Token** field is prefilled with the default Application ID `095369dede84c55797c22d4854ca6efe` – you usually don't need to change it.

**NOTE:** The Bearer Token format is `Bearer xxxxxxxxxxxxxxxxxx`. If you paste only the token, the `Bearer ` prefix is added automatically. Create it on the Spritmonitor website under [My account > Change password > API access tokens](https://www.spritmonitor.de/de/mein_account/passwort_aendern.html).

**NOTE:** The Vehicle ID is just the number of the vehicle. It is both shown in the vehicle overview and in the breadcrums upon vehicle selection:
![vehicleID](images/VehicleID.png?raw=true)

## 📈 Sensors Created

All sensors will be grouped under a device named after your vehicle (e.g., `BYD Dolphin`).

#### ℹ️ Basic Information
* Brand and Model
* License Plate
* Total Distance Traveled

#### ⛽ Last Charge / Refueling
* Last Charge/Refuel Date
* Last Charge/Refuel Odometer
* Last Trip Distance
* Last Charge/Refuel Cost
* Last Charge/Refuel Type (e.g., `notfull`)
* Last Charge/Refuel Location
* Last Charge/Refuel Country

#### 🏆 Ranking
* Ranking Position
* Total in Ranking
* Ranking's Best Consumption
* Ranking's Average Consumption

#### 🛠️ Maintenance
* Next Service (km)
* Next Service Note
* Next Service Date
* Kilometers to Next Service

#### 🧾 Latest Cost/Note Entry
Based on the entries in Spritmonitor's **Costs/Notes** section (services, repairs, insurance, tyres…):
* Last Cost Entry Date
* Last Cost Entry Odometer
* Last Cost Entry Note

These three sensors share the same attributes:
* `cost_type` and `cost` of the latest entry (the cost in your Spritmonitor currency)
* `repeat_interval_months` for recurring expenses
* `latest_by_type`: the latest entry of **each** cost type with its `date`, `odometer` and `note`, e.g. your last *Service*. Cost type names are in the language of your Spritmonitor account.

For example, a template sensor for the distance since your last service (replace the entity IDs with yours; the distance is in your vehicle's unit, km or mi):

```yaml
template:
  - sensor:
      - name: "Distance since last service"
        state: >
          {% set service = (state_attr('sensor.vw_golf_last_cost_entry_note', 'latest_by_type') or {}).get('Service') %}
          {% set odometer = states('sensor.vw_golf_last_charge_refuel_odometer') | float(0) %}
          {{ (odometer - service.odometer) | round(0) if service and service.odometer and odometer else none }}
```

---

#### 🔥 Specific Sensors (if type is Combustion)
* Fuel Capacity
* Total Fuel Consumed
* Average Consumption
* Last Refuel Quantity
* Last Refuel Price/Liter
* Last Refuel Consumption
* Estimated Fuel Level
* Estimated Range

#### ⚡️ Specific Sensors (if type is Electric)
* Battery Capacity (in `kWh`)
* Total Energy Charged
* Average Energy Consumption
* Average Electric Efficiency (in mi/kWh or km/kWh e.g. 3.4 mi/kWh)
* Last Charge Energy
* Last Charge Price/kWh
* Last Charge Consumption
* Full Battery Range Estimate
* Monthly Energy Charged (energy charged so far this calendar month)

---

#### 🚗⚡️ Specific Sensors (if type is PHEV)
When a vehicle is configured as a Plug-in Hybrid, the integration will create **both** of the above groups: the full set of **🔥 Combustion Sensors** and the full set of **⚡️ Electric Sensors**, allowing for a complete overview of the vehicle.

Fuel and charging entries are matched to the right sensors by the tank types in Spritmonitor, so it works however your tanks are numbered (for example with electricity as tank 1). If Spritmonitor's tank list can't be loaded, tank 1 is taken as fuel and tank 2 as electricity.

---

#### 🧠 Calculated Sensors
* **For Combustion and Electric vehicles**, these common sensors are created:
    * Consumption Trend
    * Consumption Consistency
    * Average Charge/Refuel Quantity
    * Average Days Between Charges/Refuels
    * Price Variability
    * Eco Driving Index
    * Cost per Distance (lifetime fuel/charging costs of the tank divided by the distance they cover, as on Spritmonitor)
    * Cost per 100 km/mi (same calculation as Cost per Distance, scaled to 100 distance units like on Spritmonitor)
* **For PHEV vehicles**, these sensors are created **twice**—once for each fuel type—with clear names to distinguish them (e.g., `Cost per Distance (Fuel)` and `Cost per Distance (Electric)`).

## ⚡ Charging log
Electric and plug-in hybrid vehicles can log every charge to Spritmonitor by themselves, without an automation. The log is **off by default** and is turned on per vehicle.

### Turning it on
Go to **Settings > Devices & services > Spritmonitor**, choose your vehicle's **Configure**, then **Charging log**, and pick:

| Option | What to pick |
|---|---|
| **Charging log** | **Off**, **Log only (don't send)** or **Send to Spritmonitor** |
| **Wallbox or energy meter** | A total energy (kWh) counter of your wallbox, or a meter that measures **only this car**. Used for charges at home. |
| **Car's energy of the last charge** | Optional. The car's own figure for its last charge, used when the wallbox didn't measure the charge (e.g. public charging). |
| **Odometer** | Required. The car's odometer. |
| **Battery level** | Recommended, and required if you don't pick a wallbox or meter. Detects charges and records the battery level after charging. |
| **Plugged in** | Optional. A plug sensor of this car (`binary_sensor`). If set, charging only counts while this car is plugged in. |
| **Minimum charge** | Charges smaller than this are not sent (default 0.5 kWh). |

You need the odometer and at least one energy source. Start with **Log only**: every charge then shows up on the new **Charging log** sensor with exactly what would have been sent, and nothing is sent. Once you're happy with it, switch to **Send to Spritmonitor**.

The other pages under **Configure** are optional: **Entry details**, **Charging place** and **Cost of charging** (below).

### How charges are detected
- A charge starts when the meter moves or the battery level rises while the car stands still. The car's per-charge figure counts while a charge is open, or if it changed just before one started (cars often report both at once). A figure that arrives late, after the car has driven off, is ignored rather than opening a charge at the next stop; if it arrives just before a new charge there, the new charge's own figure replaces it rather than being added to it.
- A charge is sent **when the car drives off** (the odometer moves). A charge that pauses and resumes, an unplug and re-plug, or a top-up a few hours later all become **one entry** as long as the car hasn't moved.
- **Energy is measured, never estimated.** The wallbox or meter's increase is used; if it didn't move, the car's own per-charge figure. That figure usually covers one session only, so when one entry spans several sessions (the figure drops, or with a plug sensor the car is plugged in again) they are added up. Without either source, nothing is sent. Battery level × capacity is never used.
- The entry is full at 99% or more (sent to Spritmonitor as 100%), otherwise partial with the battery level after charging. No trip is sent: Spritmonitor works out the distance from the odometer and the entry before it, so charges you add by hand are taken into account.
- Readings that can't be right are ignored: `unavailable` sensors, a battery level or odometer of 0, an odometer going backwards and impossible jumps of the meter. Energy metered while the car also drove (for example while Home Assistant was offline) can't be placed in a charge, so it isn't counted rather than being filed as one huge charge.
- For a plug-in hybrid, charges go to the vehicle's electricity tank.

### Sending, retries and restarts
- The open charge and any unsent charges are stored, so a restart doesn't lose them.
- Each charge is sent with a `clientid`, so a retry can't create a duplicate. Once Spritmonitor has confirmed a charge, it is never sent again: a charge you delete in Spritmonitor stays deleted.
- If sending fails, it is retried after 5, 15 and 60 minutes, then every hour. After three failures a repair issue appears under **Settings > System > Repairs**.
- If Spritmonitor refuses the token, you're asked to re-enter it. Nothing more is sent until then, and the waiting charges are sent afterwards.
- If Spritmonitor rejects a charge, a repair issue shows its reason; that charge isn't retried.
- Unsent charges are never dropped. If you switch to **Log only** or **Off** while some are waiting, they are kept and a repair issue says how many; switch back to **Send to Spritmonitor** to send them. Charges made while the log is **Off** are not logged later.

### Entry details
What the Spritmonitor app asks for when you add a charge can be filled in too. Each detail is either a fixed value or read from an entity when the charge starts, such as a dropdown helper or a template sensor. Leave anything you don't know empty: a wrong fixed value ends up on every charge, all year round.

| Detail | How it's filled in |
|---|---|
| **Note** | Fixed text on every entry, e.g. `Home charge (HA)`. |
| **Tyres** / **Driving style** / **Roads** | A fixed choice, or an entity whose state says it (e.g. `Winter`, `Eco`, `motorway, city`). The entity wins when its state can be read. |
| **A/C** / **Park heating** / **Trailer** | An entity each. Ticked if it was on at any time since the previous charge, e.g. the car's climate control or a template binary sensor. |
| **Trip computer** (consumption, quantity, average speed) | Entities from the car, read when the charge starts. Spritmonitor stores them in the vehicle's trip computer unit, so they're converted to it (e.g. mi/kWh to kWh/100 km). The average speed goes in km/h or mph to match the trip computer's unit (mph for mi/kWh or MPG), which can differ from the vehicle's distance unit. A value in a unit that can't be converted, such as l/100 km for an electric trip computer, isn't sent. |

Charges measured by the wallbox are sent as AC charges, with the charging time and the average power.

### Charging place
- **Car location**: the car's device tracker (or a person). A charge at home gets your **company**, **location** and **country** for home (e.g. `Ohme`, `Home`, United Kingdom). The country is picked from the countries Spritmonitor knows, starting from Home Assistant's own. A charge in another zone gets the zone's name as its location. Without a tracker, charges your wallbox measured count as home.
- **Send the position** (off by default): sends the charging position, i.e. the car's location, or your home's coordinates at home.

The place is taken when the charge starts, so it's still right after the car has driven off.

### Cost of charging
| Cost | What's sent |
|---|---|
| **No cost** (default) | No price. |
| **Fixed price per kWh** | kWh × your home tariff. |
| **Price per kWh from an entity** | Each kWh at the rate when it went in, e.g. from your energy supplier's current-rate sensor. A charge that runs across peak and off-peak hours gets the right total. |
| **Cost from an entity** | The increase of a cost sensor during the charge, e.g. the charger's session cost. |

The fixed price and the price sensor are your home tariff, so they apply to every charge at home and never to a charge elsewhere. "At home" is what the car's location tracker said when the charge started; without a tracker, it's a charge your wallbox measured. A charge only the car measured (e.g. the wallbox was offline) is priced by when its battery level rose, so a charge waiting for a cheap slot gets the slot's rate. The price is sent as a total in the currency of your previous charges in Spritmonitor, otherwise your Spritmonitor account's currency.

If your tariff changes now and then and there's no sensor for it, create a **Number** helper (Settings > Devices & services > Helpers) for the price per kWh, pick it as the price entity, and update it when your tariff changes.

### The Charging log sensor
Its state is **Idle**, **Charge open** (a charge has started and will be sent when the car drives off) or **Waiting to retry**. Its attributes show the open charge, the number of unsent charges and the last 10 finished charges (newest first), each with its result (`sent`, `logged_only`, `skipped` or `rejected`), the reason if it wasn't sent, what was sent and Spritmonitor's entry id. A skipped charge (below the minimum, or no measured energy) is listed there too, so nothing disappears without trace. Every finished charge also fires a `spritmonitor_charge_logged` event, which you can use for a notification.

### ⚠️ Before you turn it on
- **Use a meter that measures only this car.** A whole-house meter, or a wallbox shared with another car without a plug sensor, would log energy the car didn't get.
- **Don't run it alongside your own automation** that sends charges, or every charge is logged twice. Use **Log only** to compare the two first.
- **Check the car's "energy of the last charge" sensor.** Some car integrations estimate it from battery level × capacity (mg-saic-ha's does) rather than measuring it. Don't pick one of those; use a wallbox or meter for that car instead.

## ⛽ Logging a refuel (or a charge) by hand
Refuels can't be detected like charges (a fuel level sensor can't tell how much went in or what it cost), so there's a form for them instead. It's a script blueprint: tap a button, enter the amount and, if you like, the price, and it's sent to Spritmonitor. The date, the odometer, the fuel sort and the unit are filled in for you from the car and your previous entry on the tank. It works for charges too, e.g. a public charge the charging log didn't catch.

[![Import the refuel form blueprint into Home Assistant.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2Fmatbott%2Fhome_assistant_Spritmonitor%2Fblob%2Fmain%2Fblueprints%2Fscript%2Fspritmonitor%2Flog_refuel.yaml)

1. Import the blueprint with the button above, then **Create script** from it.
2. Pick the **vehicle** and, ideally, the car's **odometer sensor** (it's converted to the vehicle's distance unit in Spritmonitor). Without one, the form asks for the odometer.
3. Leave **Tank** empty for the vehicle's fuel tank, or an electric car's battery. A plug-in hybrid can have two scripts from the blueprint: one for refuels with **Tank** empty, and one for charges with its battery's tank (usually `2`). A diesel's AdBlue tank is usually `2` too.
4. Add a button to a dashboard that opens the form (use your script's entity ID):

```yaml
type: button
entity: script.log_a_refuel_or_charge_to_spritmonitor
name: Log a refuel
icon: mdi:gas-station
tap_action:
  action: more-info
```

The form asks for the **amount** (in the unit of your previous entries on the tank: usually litres for fuel, kWh for a charge), the **total price**, whether it was **full**, and optionally the **odometer**, **station** and a **note**. A notification confirms each entry once Spritmonitor has stored it. A second tap while the form is still sending is ignored. Two entries that look alike (same amount on the same day) are always kept as two.

The first entry on a tank needs the fuel sort and unit, so add that one in the Spritmonitor app or website.

## Sending data back to Spritmonitor
The `spritmonitor.add_fueling` action adds a fueling or charge to Spritmonitor. For charging, the built-in [charging log](#-charging-log) does this for you; use the action for anything else, or if you'd rather build your own automation (but not both for the same charges).

### What the action fills in for you
Since 4.8.0, these fields can be left out:

| Field | Left out, it's |
|---|---|
| `tank_id` | The vehicle's fuel tank (an electric car's battery). |
| `trip` | Left to Spritmonitor, which works it out from the odometer and the entry before it on the tank. A trip you give is still sent: a smaller one is a deliberate correction, e.g. part of the stretch was driven on a car's other fuel. |
| `fuelsort_id`, `quantity_unit_id` | The same as your previous entry on the tank. |
| `odometer` | Read from `odometer_entity` if you give one, converted to the vehicle's distance unit in Spritmonitor. |

`country` takes Spritmonitor's country id, as the action's dropdown sends it. In YAML you can also give a country code, Spritmonitor's (`GB`, `D`) or ISO (`DE`), which is turned into the id (Spritmonitor ignores letter codes). An unknown value doesn't stop the entry: it's stored without a country and a warning is logged.

### Safe retries with `clientid`
Pass an optional `clientid`: an id you generate for the entry, exactly 32 hexadecimal digits. If the same entry is sent again with the same `clientid` (a retry, or the automation running twice), Spritmonitor updates the stored entry instead of adding a second one. Home Assistant's `md5` filter gives a suitable id, for example from the vehicle and the time it was plugged in:

```yaml
clientid: "{{ (vehicle_device_id ~ plugged_in_time) | md5 }}"
```

An empty `clientid` is treated as none. Any other value that isn't 32 hexadecimal digits is refused, as Spritmonitor would otherwise silently ignore it.

Note: if you delete an entry in Spritmonitor, sending it again with the same `clientid` adds it back. Don't resend a charge after it has been stored.

### Getting the stored entry back
The action returns the id of the stored entry. Use `response_variable` to read it, for example in a notification: `{{ sent.id }}`.

If Spritmonitor rejects the entry, the action fails with Spritmonitor's reasons (e.g. `quantity: Value is required and can't be empty`), so a broken automation doesn't go unnoticed.

### Example: log each home charge once
This automation logs a charge when the car is unplugged, once per plug-in. It needs:

- a toggle helper `input_boolean.ev_charge_to_log`: plugging in turns it on, so a sensor blip while unplugged can never log a charge again
- a number helper `input_number.odometer_at_last_charge`, for the distance driven since the last charge
- your car's plug sensor, battery level and odometer, and your charger's energy and cost for the session

Replace the entity IDs and the `vehicle_device` with your own. `tank_id` is your electricity tank: `1` for an EV, usually `2` for a PHEV.

```yaml
alias: "EV: log home charges to Spritmonitor"
description: Plugging the car in arms the log; unplugging sends the charge once.
triggers:
  - trigger: state
    entity_id: binary_sensor.my_ev_charging_cable
    to: "on"
    id: plugged_in
  - trigger: state
    entity_id: binary_sensor.my_ev_charging_cable
    to: "off"
    id: unplugged
actions:
  - choose:
      - conditions:
          - condition: trigger
            id: plugged_in
        sequence:
          - action: input_boolean.turn_on
            target:
              entity_id: input_boolean.ev_charge_to_log
      - conditions:
          - condition: trigger
            id: unplugged
          - condition: state
            entity_id: input_boolean.ev_charge_to_log
            state: "on"
        sequence:
          - if:
              - condition: numeric_state
                entity_id: sensor.ev_charging_energy_today
                above: 0.5
            then:
              - action: spritmonitor.add_fueling
                data:
                  vehicle_device: da208b77aff3c937ebf0bce607dc4174
                  tank_id: "1"
                  date: "{{ now().strftime('%Y-%m-%d') }}"
                  quantity: "{{ states('sensor.ev_charging_energy_today') | float(0) | round(2) }}"
                  type: "{{ 'full' if states('sensor.my_ev_battery_level') | int(0) >= 98 else 'notfull' }}"
                  fuelsort_id: "19"
                  quantity_unit_id: "5"
                  odometer: "{{ states('sensor.my_ev_odometer') | int(0) }}"
                  trip: >-
                    {{ (states('sensor.my_ev_odometer') | float(0)
                        - states('input_number.odometer_at_last_charge') | float(0)) | round(1) }}
                  price: "{{ states('sensor.ev_charging_cost_today') | float(0) | round(2) }}"
                  currency_id: "4"
                  pricetype: "0"
                  percentage: "{{ states('sensor.my_ev_battery_level') | int(0) }}"
                  charge_info_source: source_wallbox
                  charge_info_ac_dc: ac
                  # Same plug-in, same id: a retry updates the entry instead of adding another
                  clientid: >-
                    {{ ('da208b77aff3c937ebf0bce607dc4174'
                        ~ states.input_boolean.ev_charge_to_log.last_changed) | md5 }}
                response_variable: sent
              - action: persistent_notification.create
                data:
                  title: Charge logged to Spritmonitor
                  message: >-
                    {{ states('sensor.ev_charging_energy_today') }} kWh stored as entry {{ sent.id }}
              - action: input_number.set_value
                target:
                  entity_id: input_number.odometer_at_last_charge
                data:
                  value: "{{ states('sensor.my_ev_odometer') | float(0) }}"
          - action: input_boolean.turn_off
            target:
              entity_id: input_boolean.ev_charge_to_log
mode: queued
```

Only send what you actually know. Fixed values for tyres, A/C, heating or road types end up on every charge all year round, so leave them out or set them from real state.

## Troubleshooting

-   **Integration not found:** After installation, make sure you have restarted Home Assistant.
-   **Sensors unavailable:** Ensure your API credentials (Vehicle ID and Bearer Token) are correct and that Home Assistant has an active internet connection. Check the logs under **Settings > System > Logs** for errors.
-   **"Re-authentication required" / token rejected:** If Spritmonitor refuses your Bearer Token or Application ID (for example after you revoked the token), Home Assistant shows a re-authentication prompt under **Settings > Devices & services** instead of failing silently. Create a new token under [API access tokens](https://www.spritmonitor.de/de/mein_account/passwort_aendern.html) and enter it there; no need to remove and re-add the vehicle. The same prompt appears when `spritmonitor.add_fueling` is refused.
-   **Repairs:** Problems that would otherwise only be in the log appear under **Settings > System > Repairs**, one per vehicle and kind, and go away by themselves once the problem is gone:
    -   **An entry couldn't be stored**: `spritmonitor.add_fueling` failed (Spritmonitor rejected the entry, couldn't be reached, or a value it needs couldn't be worked out), with the reason. In an automation the error otherwise only reaches the log and the automation's trace. It clears once the vehicle's next entry is stored.
    -   **A value was left out**: an entry was stored, but a value Spritmonitor can't take was left out of it, e.g. an unknown `country` or a trip computer figure in a unit that can't be converted. It clears once an entry goes through without that problem.
    -   The charging log's own problems (a charge rejected, sending keeps failing, unsent charges waiting) appear there too; see [Sending, retries and restarts](#sending-retries-and-restarts).

## 🤝 Contributions

Contributions are welcome! Feel free to open an issue or submit a pull request.

### Running the tests
The integration has an automated test suite that runs on every pull request. To run it locally (Python 3.13):

```bash
pip install -r requirements_test.txt
pytest
```

The tests never call the real Spritmonitor API; responses are mocked from the [API description](https://api.spritmonitor.de/doc). When you add a sensor, add its name to `strings.json` and every file in `translations/`; a test checks that no language is missing a text.

## License

This project is licensed under the MIT License. See the `LICENSE` file for details.

## 🙏 Acknowledgements

* **@matbott** - Original creator and maintainer.
