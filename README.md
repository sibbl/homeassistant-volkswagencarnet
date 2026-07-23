[![hacs_badge](https://img.shields.io/badge/HACS-Default-orange.svg)](https://github.com/hacs/integration)
![Version](https://img.shields.io/github/v/release/robinostlund/homeassistant-volkswagencarnet)
![Downloads](https://img.shields.io/github/downloads/robinostlund/homeassistant-volkswagencarnet/total)
![CodeStyle](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)
![Known Vulnerabilities](https://snyk.io/test/github/robinostlund/homeassistant-volkswagencarnet/badge.svg)
[![CodeQL](https://github.com/robinostlund/homeassistant-volkswagencarnet/actions/workflows/codeql-analysis.yml/badge.svg)](https://github.com/robinostlund/homeassistant-volkswagencarnet/actions/workflows/codeql-analysis.yml)



# Volkswagen Connect - An Home Assistant custom component to interact with the VW Connect service. (EU ONLY)

This branch uses Volkswagen's current CARIAD BFF vehicle API and its documented
OAuth authorization-code flow.

## Support the Project

[![buy me a coffee](https://www.buymeacoffee.com/assets/img/custom_images/yellow_img.png)](https://www.buymeacoffee.com/robinostlund)

## Description

Welcome to the **Volkswagen Connect** custom component for [Home Assistant](https://www.home-assistant.io), allowing you to interact with the Volkswagen Connect service and your car.

This component supports **Volkswagen Connect vehicles** such as the Passat, Golf, e-Golf, Tiguan, ID series, and more. An active VW online subscription connected to your car is required. New electric vehicles, including the ID series, are also supported.

Most of the features available in the official "Volkswagen Connect" app are accessible through this integration.

> **Note:** So far, this component has only been reported to work successfully with cars sold in the **EU**. Contributions to support vehicles outside the EU, such as in the US, are welcome. Currently, we do not have access to non-EU VW Connect accounts to verify functionality.

## Installation

### Install with HACS (recommended)

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=robinostlund&repository=homeassistant-volkswagencarnet&category=Integration)

Or, search for `Volkswagen Connect` in HACS and install it under the **Integrations** category.

1. Restart Home Assistant.
2. In the Home Assistant UI, go to **Settings → Integrations**, click **+ Add Integration**, and search for **Volkswagen Connect**.

HACS will track updates automatically, making it easy to upgrade this component to the latest version.

### Manual Installation

<details>
<summary>More Details</summary>

- Download the `volkswagencarnet.zip` file from the latest [published release](https://github.com/robinostlund/homeassistant-volkswagencarnet/releases).
- Extract the contents of `custom_components` into the `<config directory>/custom_components` folder of your Home Assistant installation.
- Restart Home Assistant.
- In the Home Assistant UI, go to **Settings → Integrations**, click **+ Add Integration**, and search for **Volkswagen Connect**.

The CARIAD client is included in this integration; no separate
`volkswagencarnet` Python package is required.

</details>

## Configuration
* Restart Home Assistant
* Add and configure the component via the UI: Configuration > Integrations > search for "Volkswagen Connect" and follow the authorization wizard.
* All available features of your car should be added automatically after you have selected the VIN

### Configuration flow settings
* Name your car - Enter a custom name, defaults to VIN (Optional)
* Username/Password - retained in the first form for familiar password-manager UX. They are not sent to Volkswagen or stored by the integration. Sign-in happens on Volkswagen's own authorization page.
* Region - The country where the car was sold (Required)
* Mutable - If enabled you can interact with the car, if disabled only data from the car will be presented (Optional)
* S-PIN - Required for some specific options such as lock/unlock (Optional)
* Distance unit conversion - Select if you wish to use "Scandinavian mile (mil)" or Imperial Miles (mi) instead of km (Optional, default is km)
* Sensors update interval (min) - Set how often data is fetched from your vehicle (default: 5 minutes, range: 0-60). Lower values provide more frequent updates but use more API calls. Set to 0 to disable automatic updates (manual refresh only). You can also adjust this per vehicle after setup using the "Scan Interval" number entity.

### Volkswagen authorization

The Volkswagen app client redirects to `weconnect://authenticated`. Home
Assistant cannot register that mobile-app scheme, and the server is not known
to accept a Home Assistant callback URI. The setup flow therefore displays the
Volkswagen authorization link and asks you to paste the complete final
`weconnect://authenticated?...` address from the browser address bar. The flow
validates its `state` value before exchanging the short-lived code.

No Android attestation is generated or emulated. If Volkswagen remotely
requires Play Integrity, setup reports that restriction explicitly. In that
case the non-attested flow cannot be completed by this integration.

Existing entries are migrated in place and keep their vehicle selection,
resource options, names, entity unique IDs, S-PIN, conversion, and scan
interval. Because passwords cannot be converted into OAuth tokens, an existing
entry needs a one-time reconnect after upgrading.

![image](https://raw.githubusercontent.com/robinostlund/homeassistant-volkswagencarnet/master/resources/integration_config.png)

> **Note:** Volkswagen can throttle BFF requests. Reads advertise a minimum
> 30-second poll rate, and a `429 Retry-After` response is honored across later
> requests. The default five-minute Home Assistant interval is deliberately
> conservative; a ten-minute interval is still recommended when the official
> app is used heavily.

## Having Issues with This Component?

Before creating an issue, please ensure that the VW Connect service works properly for your account via a web browser. Check not only login but also that the service interacts with your car correctly, including sensor updates and location tracking. 

This component relies entirely on the VW Connect service — if their service is experiencing issues, this integration will not function. It is only as reliable as the VW Connect platform itself.

## Enable debug logging

Check out this Wiki page:
https://github.com/robinostlund/homeassistant-volkswagencarnet/wiki/Enabling-Debug-Logging-in-Home-Assistant

## Acknowledgements

A heartfelt thank you to all contributors - your code, feedback, testing, and support are what keep this project moving forward.

Every contribution, big or small, is truly appreciated! ❤️
