# xFlow til Power Automate Desktop

Læs en xFlow-vedhæftning og opret en datatabel med ét datapunkt pr. række. Barselsaftalen giver 42 rækker med 11 kolonner. Python bruger kun standardbiblioteket.

## Installation på robotmaskinen

1. Hent ZIP-filen under **Releases**. Pak filerne ud direkte i `C:\RPA\xflow`. Kontrollér, at `xflow_datatabel.py` og `xflow_feltkort.json` ligger ved siden af hinanden.
2. Brug en lokal CPython-installation, fx Python 3.12. Robotbrugeren skal have læseadgang til mappen og inputfilen.
3. Start med den syntetiske testfil. Åbn evt. PowerShell i mappen og kør `python .\xflow_datatabel.py .\Test_Barselsaftale.json`. Kommandoen skriver ét JSON-objekt til konsollen.

## Byg flowet i PAD

Brug et klassisk desktopflow med procentnotation. Opret tabellen på ny for hver sag. Brug handlingernes **On error** til at afslutte den aktuelle sag ved kørselsfejl, tomt output eller ugyldig JSON.

1. **Set variable** – giv `XFlowJsonPath` værdien `C:\RPA\xflow\Test_Barselsaftale.json` uden anførselstegn. I drift bruges den fulde sti til den gemte originale JSON-vedhæftning fra Outlook.
2. **Run Python script** – vælg CPython, angiv den lokale Python-installationsmappe og indsæt hele indholdet af `PAD_script.txt`. Ret også stien i kodeblokken, hvis installationsmappen ændres. Lad Module folder paths stå tomt. Behold outputnavnet `PythonScriptOutput`.
3. **Convert JSON to custom object** – brug `%PythonScriptOutput%` som input og navngiv resultatet `XFlowResult`.
4. **If** – sammenlign `%XFlowResult['success']%` med den booleske værdi `%False%`. Ved fejl vises `%XFlowResult['errorMessage']%`. Afslut denne sag og undgå at genbruge data fra forrige sag.
5. **Create new data table** – navngiv tabellen `XFlowDataTable`. Opret følgende kolonner i den viste rækkefølge og fjern eventuelle tomme datarækker.

| Nr. | Kolonnenavn |
|---:|---|
| 1 | ID |
| 2 | Forretningsfelt |
| 3 | JSON-identifier |
| 4 | Værdifelt i JSON |
| 5 | Datatype |
| 6 | Påkrævet |
| 7 | Værdi |
| 8 | Matchstatus |
| 9 | Bruges i step/gateway |
| 10 | Kilde |
| 11 | Bemærkning / afklaring |

6. **For each** – gennemløb `%XFlowResult['rows']%` med variablen `CurrentRow`. Inde i løkken vælges **Insert row into data table** med `%XFlowDataTable%`, **End of data table** og `%CurrentRow%` i **New value(s)**.
7. Efter løkken skal `%XFlowDataTable.RowsCount%` svare til `%XFlowResult['rowCount']%`. Stop sagen ved afvigelse.
8. **If** – når `%XFlowResult['validationPassed']%` er `%False%`, send sagen til manuel kontrol. Gennemløb `%XFlowResult['errors']%` og læs felterne `id` og `status` på hver fejl. Ved godkendt udtræk kan flowet fortsætte med faglige kontroller.

## Første test

Kontrollér i PAD, at begge flag er sande, at tabellen indeholder 42 rækker og at følgende opslag giver de forventede værdier.

| Udtryk | Forventet resultat |
|---|---|
| `%XFlowResult['fieldValues']['D01']%` | 001234 som tekst |
| `%XFlowResult['fieldValues']['D09']%` | 6 som tal |
| `%XFlowResult['fieldValues']['D10']%` | 2027-01-04 |
| `%XFlowResult['fieldValues']['D15']%` | True |
| `%XFlowResult['fieldStatus']['D08']%` | Afventer opslag i SAP |
| `%XFlowResult['fieldStatus']['D20']%` | Ikke relevant |

Test også en kopi med tomt medarbejdernummer. Forvent success = True og validationPassed = False med fejl på D01. En ukendt skabelon giver success = False. Brug kun testdata, mens du afprøver flowet.

## Afgrænsning og nye blanketter

- Datoer leveres som ISO-tekst. Brug **Convert text to datetime** med formatet `yyyy-MM-dd` før datoberegninger. D24 er tidspunktet for oprettelse i xFlow. Hent mailens modtagelsestid i Outlook, hvis den er nødvendig.
- D18 og D25 bygger på dokumentreferencer. Kontrol af faktiske bilag, SAP-opslag, grænser for orlov og registrering hører til i de efterfølgende trin. Ved Ja til udskydelse kræver D20 manuel afklaring, indtil felterne D20–D22 er kortlagt.
- Opslagsobjektet fieldValues er et øjebliksbillede. Efter opdatering af en række i PAD skal efterfølgende trin læse den nye værdi fra tabellen eller en særskilt variabel.
- Tilføj en profil under `profiles` med skabelonens GUID i små bogstaver. Angiv `blanket_name` og en liste med unikke felt-ID'er. Kopiér fx D01 til tekst, D10 til dato og D16 til en betinget værdi. Angiv `source.identifier` og `source.keys` for selve opslaget, og opdatér også visningsfelterne. Brug `when` til et styrende ja/nej-felt og `source.under` til en overordnet identifier. Test både Ja og Nej. Behold de fælles 11 kolonner.
- Gem kode og feltkort adskilt fra indkomne dokumenter. Brug en separat sagsspecifik mappe til hver vedhæftning. Log kun nødvendige fejl-ID'er og statusser.
