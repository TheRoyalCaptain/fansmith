# Fansmith

Beheer de fans van je computer met profielen op Ubuntu. [English version](README.md)

> **Bèta.** Getest met nagebootste hardware; resultaten op echte hardware staan hieronder. Als er
> iets misgaat met fanregeling kan een computer oververhitten. Gebruik op eigen risico.

![Overzicht](docs/screenshots/nl/overview.png)
![Fancurve](docs/screenshots/nl/fans.png)

*De schermafbeeldingen komen uit de ingebouwde demo met nagebootste hardware.*

## Mogelijkheden

- Live temperaturen, toerentallen en het actieve profiel
- Ultrastil, Stil, Gebalanceerd, Prestaties, Maximaal vermogen en Automatisch (BIOS), plus eigen profielen met import/export
- Een curve per fan met versleepbare punten en zelfgekozen temperatuursensoren
- Of een vast percentage of doeltoerental, per fan of voor alle fans tegelijk (negeert de
  temperatuur tot de veiligheidsgrens; voor rpm is een toerentalmeting nodig)
- Rollen (CPU-koeler, pomp, koeling videokaart, kastfan) die de laagste snelheid bepalen
- Ook via het icoon in de bovenbalk, rechtsklikken op het dock-icoon, Ctrl+1 tot en met Ctrl+6, of
  een terminal: `fansmith-ctl status`, `fansmith-ctl use silent`, `fansmith-ctl all 60` (koppel die
  in Instellingen van GNOME aan eigen sneltoetsen)
- Automatisch wisselen per game of app, en een nachtstand
- Meldingen bij hitte en fanproblemen, een temperatuurgrafiek, °C of °F
- De laagste snelheid per fan meten; vertraging tegen korte temperatuurpieken
- Back-up van alle instellingen, een anoniem hardwarerapport, terug naar de vorige versie
- Start bij het inloggen op de achtergrond (aan te passen bij Instellingen); de fans worden al
  vanaf het opstarten geregeld
- Engels en Nederlands, volgens de systeemtaal
- Updates: automatisch installeren, alleen downloaden of helemaal niet

## Installeren

Ubuntu 24.04 of nieuwer. Eén commando in een terminal:

```sh
wget -qO- https://raw.githubusercontent.com/TheRoyalCaptain/fansmith/main/install.sh | sudo sh
```

Dit voegt de ondertekende APT-repository toe en installeert de app. Lees gerust eerst
[install.sh](install.sh). Liever geen script naar `sudo` sturen? Download de `.deb` en
`SHA256SUMS` van de [releasepagina](https://github.com/TheRoyalCaptain/fansmith/releases), voer
`sha256sum -c SHA256SUMS` uit en daarna `sudo apt install ./fansmith_*_all.deb`.

Open **Fansmith** via het appmenu. De BIOS blijft de baas totdat je een profiel kiest; daarna
volgen alle ondersteunde fans dat profiel, zonder instellen. Geef daarna bij **Fans** aan wat elke
fan koelt: tot die tijd draait hij op minimaal 50% en volgt hij de warmste van CPU en videokaart.
Controleer één keer of elke fan reageert (**Fan testen**).

## Verwijderen

```sh
sudo apt remove fansmith    # geeft de fans terug aan de BIOS
sudo apt purge fansmith     # verwijdert ook instellingen en profielen
```

## Updates

Het pakket voegt een eigen ondertekende APT-repository toe. Kies bij **Instellingen** wat er met
een nieuwe versie gebeurt. Zelf installeren kan met de knop in de app of met `sudo apt upgrade`;
ook Ubuntu's Software-updater kan de nieuwe versie aanbieden.

## Hardware

| Hardware | Ondersteuning |
|---|---|
| Moederbordchips van ITE (`it87`), Nuvoton (`nct6775`, `nct6687`), Fintek en Winbond | Regelen |
| AMD-videokaarten met de klassieke `pwm`-interface | Regelen |
| AMD-kaarten met een firmwarecurve (RX 7000 en nieuwer), NVIDIA, Intel | Niet geregeld |
| Laptops | Alleen uitlezen |
| Waterkoelers en fanhubs via USB | Niet ondersteund |

**Op echte hardware gecontroleerd:** nog niets.

Fansmith installeert nooit drivers. Veel Gigabyte-borden hebben de driver
[frankcrawford/it87](https://github.com/frankcrawford/it87) nodig voordat moederbordfans
zichtbaar zijn. Volg de uitleg daar, en onderteken bij Secure Boot de module in plaats van de
beveiliging uit te zetten. Gebruik `force_id`, `fix_pwm_polarity`, `ignore_resource_conflict` en
`acpi_enforce_resources=lax` niet zonder de risico's te begrijpen.

## Veiligheid

- De oorspronkelijke stand wordt vastgelegd vóór de eerste wijziging en teruggezet als de dienst
  stopt, faalt of crasht. Lukt dat niet, dan draait de fan op 100%.
- Een defecte sensor of kritieke temperatuur betekent 100%.
- CPU-fans en pompen stoppen nooit, behalve tijdens een fantest. Een fan zonder rol draait nooit onder 50%, wat voor sommige
  pompen toch te laag kan zijn (stel de rol Pomp in voor 60%).
- Tijdens een fantest stoppen alle andere geregelde fans ongeveer 15 seconden, ook de CPU-fan en
  pomp. Een test start alleen onder 65 °C en breekt af bij 75 °C.
- Vóór slaapstand gaan de fans terug naar de BIOS; daarna komt je profiel terug.

## Bekende beperkingen en risico's

- Bij een vastgelopen kernel kan geen enkel programma nog ingrijpen.
- Fans op een splitter of hub werken als één fan, en slechts één meldt zijn toerental.
- Sommige fans kunnen niet zo langzaam draaien of stoppen als de curve aangeeft.
- Gebruik geen tweede programma voor fanregeling tegelijk.
- "Automatisch (BIOS)" volgt de BIOS, die de temperatuur van je videokaart mogelijk niet kent.

## Licentie

[GPL-3.0-or-later](LICENSE)
