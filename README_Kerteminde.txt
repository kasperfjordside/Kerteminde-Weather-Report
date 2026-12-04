KERTEMINDE WEATHER & WATER LEVEL REPORT 2.6

Manual: open the macOS app, select an output folder. No login, email or API key.
The build computer needs Python 3.10+ and internet. The resulting app includes its runtime and dependencies. Build separately for
Apple Silicon (arm64) and Intel (x86_64). macOS Gatekeeper may block an app
without Developer ID signing and notarization. Follow IT rules.

Outputs: dated English report, PNG chart, semicolon-separated CSV, tab-separated
Excel row (C:H). Decimal commas in numeric CSV/clipboard values; decimal dots
in English report. Running twice on the same day replaces same-day files.
On macOS manual live runs the six numeric cells are copied using pbcopy.
Select column C and press Cmd+V.
If all six are missing, the clipboard is left unchanged and a warning shown.
If some cells are missing, blanks are preserved; check before pasting because
blank cells can overwrite existing Excel values. No direct editing of Excel.
The saved row is a fallback if the clipboard is unavailable.

Data sources (all DMI):
- Water levels: DMI website chart, station 28198, 10-minute observations and
  forecasts, unchanged from 2.1. Website endpoint is not a guaranteed public API.
- Weather: DMI Byvejr website endpoint, city 2618944 (Kerteminde).
  https://www.dmi.dk/NinJo2DmiDk/ninjo2dmidk?cmd=llj&id=2618944
  Uses DMI's actual symbol, temp (C), windSpeed (m/s) and localTimeIso fields.
  The website endpoint is not a guaranteed public API. If numeric values are
  unavailable, HARMONIE remains a numeric-only fallback. No rainfall-derived
  weather category fallback is used. Forecasts are not observed weather.
- Water temperature: OceanObs parameter tw, station 28231 (Slipshavn II), latest measurement
  within 24 hours; alternatively DKSS_IDW model at offshore point (55.4500 N,
  10.7000 E), nearest valid time within 3 hours. Model and measurement explicitly
  distinguished; Slipshavn II is a regional proxy, not a Kerteminde harbour or enclosure measurement.
- Official warnings are not checked. Category 6 is not an official warning.

Weather classification: most frequent category from DMI Byvejr symbols
within AM (08,09,10,11) and PM (12,13,14,15,16). Ties use higher category.
Storm takes precedence if conventional thunder code occurs or sustained wind
is >=24.5 m/s. The public DMI icon legend does not list thunder codes; the
conventional mapping is provisional and noted in diagnostics/report if used.
Sunny (1) includes clear night; fog is cloudy (3); sleet is snow (5).
Unknown symbols are not guessed. See https://www.dmi.dk/dmis-vejrprodukter/vejrsymboler/
Air temperature: average available hourly forecast values 08–16. Wind: mean
of available AM/PM windSpeed values. At least half of planned samples required
(except storm override); report identifies missing hours, and insufficient
fields remain blank. HARMONIE numeric fallback requires full coverage.

DMI documentation:
https://www.dmi.dk/friedata/dokumentation/authentication
https://www.dmi.dk/friedata/dokumentation/forecast-data-edr-api
https://www.dmi.dk/friedata/dokumentation/data/weather-model-harmonie-edr-api-parameter-list
https://www.dmi.dk/friedata/dokumentation/data/storm-surge-model-dkss-edr-api-parameter-list
https://www.dmi.dk/friedata/dokumentation/apis/oceanographic-observation-and-tidewater-api
Data source DMI, adapted and aggregated. https://www.dmi.dk/frie-data

Scheduled run (no dialogue or clipboard by default):
"/path/to/Kerteminde_Weather_Report.app/Contents/MacOS/Kerteminde_Weather_Report" --output-dir "$HOME/Documents/WaterLevelBot"
Add --copy to request macOS clipboard copying for CLI live runs (interactive
macOS desktop required). --no-copy disables clipboard. --no-weather skips
weather and water-temperature requests. --sample-dir is offline test mode.
No WhatsApp sending in this release.

Validation: Python syntax, user's actual 4 Dec 2026 Byvejr JSON, tests for
isolated rain symbol, storm override, unknown symbols, missing hours and stale
forecast. Offline full report/graph/CSV tested with saved 3 Dec water levels,
date-shifted Byvejr fixture and simulated Slipshavn II temperature. Mac adaptation: syntax, mocked clipboard command, and offline report tested
in Linux. Actual macOS build, Finder launch, clipboard and live API calls
require a Mac test before distribution.
A dated dmi_diagnostics.json records public data and errors.

Version 2.7: Windows clipboard uses explicit UTF-16LE with BOM. Earlier
Byvejr hours are cached locally per calendar day; later runs use the newest
available forecast for each hour, reporting cached forecast timestamps.
No retrospective weather is invented if no earlier cache exists. Existing
output files are preserved by adding time suffixes to repeat-run filenames.
These changes have not been tested on actual Windows or macOS hardware.
