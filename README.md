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

## Sending data back to Spritmonitor
The `spritmonitor.add_fueling` action adds a fueling or charge to Spritmonitor. This is useful for EVs and PHEVs: an automation can log every home charge for you.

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
