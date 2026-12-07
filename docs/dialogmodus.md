# Offener Dialogmodus

## Ziel und Umfang

Der Dialogmodus erweitert die Home Assistant Voice Preview Edition um mehrere
aufeinanderfolgende Gesprächsrunden ohne erneutes Wake Word. Die bestehende
Home-Assistant-Assist-Pipeline bleibt vollständig erhalten: Home Assistant
führt weiterhin zuerst passende lokale Intents aus und reicht andere Anfragen
an den konfigurierten Conversation Agent weiter.

Diese Version ist bewusst **halbduplex**. Das Gerät hört zu, verarbeitet die
Anfrage, spricht die Antwort und öffnet danach das Mikrofon für den nächsten
Turn. Barge-in, Full-Duplex-Audio und eine eigene VAD sind nicht enthalten.
Home Assistants Standard-VAD bleibt unverändert aktiv.

## Aktivierung und Lebensdauer

Der Konfigurationsschalter `Open dialog mode` bestimmt, ob ein normales Wake
Word eine offene Dialogsession oder den bisherigen einzelnen Assist-Lauf
startet. Der Schalter ist in der Custom Firmware standardmäßig aktiviert.

Eine Session endet bei einem der folgenden Ereignisse:

- lokales Sleep Word `Stop`,
- exakt erkannter STT-Text `Stop`, `Stopp`, `Tschüss`, `Tschüs`, `Ciao`,
  `Bye`, `Goodbye`, `Auf Wiedersehen` oder `Dialog beenden`,
- Druck auf die mittlere Taste,
- Hardware- oder Software-Mute,
- Verlust der Home-Assistant-Verbindung,
- Voice-Assistant-Fehler,
- Ablauf des Leerlauf-Timeouts ohne Sprachbeginn, während das Gerät auf eine
  Frage wartet,
- zehn Minuten Gesamtlaufzeit,
- nach der vollständig gesprochenen zwanzigsten Antwort.

Die ESPHome-Number-Entität `Dialog idle timeout` ist in Home Assistant unter den
Geräteeinstellungen verfügbar. Sie erlaubt 2 bis 30 Sekunden in Schritten von
einer Sekunde und bleibt über Neustarts erhalten. Der Standardwert beträgt
5 Sekunden. Eine Änderung, zum Beispiel auf 10 Sekunden, gilt ohne Neubuild
beim nächsten Start des Wartetimers; ein bereits laufender Timer bleibt
unverändert.

Der Leerlauf-Timer startet, sobald die Pipeline auf eine Frage wartet, und wird
nach jeder Antwort neu gestartet. Beim ersten VAD-Sprachbeginn wird er sofort
gestoppt; während Verarbeitung, Remote-ACK, TTS, Ende und Fehler läuft er nicht.
Das Zehn-Minuten-Limit gilt für die gesamte Session und wird durch Folgeturns
nicht verlängert. Der Leerlauf-Timer wird auf allen normalen und Fehler-Exit-
Pfaden gestoppt.

Nur ein reiner Exit-Befehl wird nach Normalisierung erkannt: Groß-/Kleinschreibung,
äußere Leerzeichen und Satzzeichen spielen keine Rolle; zusätzliche Wörter oder
innere Satzzeichen lösen keinen Exit aus. `Stop` ist das lokale Sleep-Word-
Modell und beendet die Session deterministisch. Die übrigen STT-Exit-Phrasen
sind Best Effort; Home Assistant kann den Text bereits verarbeitet haben,
bevor ein Abbruch vollständig am Server angekommen ist.

Wenn ausschließlich der Leerlauf-Timeout abläuft, stoppt die Firmware zuerst
die laufende Voice-Assistant-Aktivität und spielt anschließend genau einmal den
lokalen, kurzen Ton aus `sounds/dialog_idle_timeout.wav`. Danach folgt der
bestehende einzelne orangefarbene Abschlussimpuls und der Zustand wechselt zu
`sleeping`; für den nächsten Turn ist ein neues Wake Word erforderlich. Die
Wiedergabe wartet begrenzt auf den lokalen Player, damit ein Audiofehler den
Übergang in Idle nicht blockiert. Manuelle Exits und Fehlerpfade spielen den
Timeout-Ton nicht; Fehler bleiben rot. Remote-ACK und normale TTS-Antworten
bleiben in ihrer Reihenfolge unverändert.

## Lautstärke der Assist-Antworten

Unmittelbar vor jeder normalen Assist-TTS-Antwort setzt die Firmware den
lokalen Media Player auf seine höchste einstellbare Lautstufe. ESPHome bildet
diese auf das konfigurierte sichere `volume_max` ab (derzeit `0.85`); die
Obergrenze wird nicht überschritten. Dies gilt für gestreamte und nicht
gestreamte Antworten, auch außerhalb des Dialogmodus. Die Einstellung bleibt
danach für den gesamten Media Player bestehen und kann daher spätere Medien
und lokale Töne beeinflussen. Eine bestehende Stummschaltung wird nicht
aufgehoben. Remote-ACKs, Timer und lokale Fehler- oder Timeout-Töne lösen die
Lautstärkeanpassung nicht selbst aus.

## Dialogzustände und LED-Anzeigen

Der Diagnosesensor `Dialog state` veröffentlicht zusätzlich den textuellen
Zustand. Der Binärsensor `Dialog session active` zeigt, ob eine offene Session
besteht.

| Zustand | `Dialog state` | LED-Anzeige | Bedeutung |
|---|---|---|---|
| Schlafmodus | `sleeping` | normale Idle-Anzeige | Neues Wake Word erforderlich |
| Aktivierung | `activating` | kurzer grüner Ring | Dialogsession wurde geöffnet |
| Warten | `waiting` / `follow_up` | violett atmender Ring | Wake-freier Folgeturn ist bereit |
| Zuhören | `listening` | derselbe violett atmende Ring wie beim Warten | Sprache wurde erkannt; kein separater Listening-Effekt |
| Verarbeitung | `processing` | langsam amber atmender Ring | STT, lokales Routing oder Agent laufen |
| Remote-Bestätigung | `remote_ack` | unverändert langsam amber | Remote-Agent hat übernommen; nur der Textzustand ändert sich |
| Antwort | `replying` | derselbe Amber-Ton mit schnellerem Puls | TTS-Antwort wird vorbereitet oder gesprochen |
| Beenden | `ending` | genau ein kurzer orangefarbener Impuls, danach Sleep | Session wird geschlossen |
| Fehler | `error` | rotes Blinken | Session wurde sicher abgebrochen |

Folgende Zustände behalten höhere Priorität als Dialoganzeigen:

1. Voice-Kit-Startfehler und Provisionierung,
2. fehlende WLAN- oder Home-Assistant-Verbindung,
3. physische Bedienung,
4. klingelnde Timer,
5. native Voice-Assistant-Fehler und Not-ready,
6. Hardware- oder Software-Mute.

Nach einer Antwort wechselt die Anzeige nicht in dauerhaftes Idle, sondern
zurück auf den violetten Folgeturn-Zustand, solange die Session aktiv ist. Die
letzte Antwort (Turn 20) wird vor dem normalen Ende vollständig gesprochen.

## Lokale Remote-Bestätigung

Die Firmware enthält die vorgerenderte deutsch-österreichische Ansage
`Einen Moment.`. Sie wird vollständig lokal aus
`sounds/remote_ack_einen_moment.mp3` abgespielt und benötigt weder TTS noch
einen zusätzlichen Netzwerkzugriff.

Dafür stellt ESPHome die Native-API-Aktion `dialog_remote_ack` bereit. In Home
Assistant erscheint sie unter der ESPHome-Domain mit dem tatsächlichen
Gerätenamen, beispielsweise:

```yaml
action: esphome.home_assistant_voice_0a6c07_dialog_remote_ack
```

Die Aktion spielt nur dann etwas ab, wenn eine Dialogsession aktiv und das
Gerät nicht stumm ist. Sie ist Fire-and-forget: Ein Fehler bei der Bestätigung
darf die eigentliche Remote-Anfrage nie blockieren. Der Diagnosezustand wechselt
zu `remote_ack`; die LED bleibt dabei auf der langsamen Amber-Verarbeitung.

### Routing-Vertrag

Die Firmware selbst kennt Home Assistants Entscheidung zwischen lokalem Intent
und Remote-Agent nicht. Deshalb darf ausschließlich die Conversation-Agent-
Integration diese Aktion aufrufen, und zwar erst dann, wenn Home Assistant die
lokalen Intent- und Sentence-Trigger-Prüfungen abgeschlossen und tatsächlich
den Remote-Agenten ausgewählt hat.

Für die Nanobot-Integration bedeutet das:

1. `ConversationInput.satellite_id` beziehungsweise `device_id` auswerten.
2. Beim Eintritt in `conversation.nanobot` die zum Satelliten gehörende
   ESPHome-Aktion ohne Warten auslösen.
3. Danach die Remote-Anfrage sofort und parallel fortsetzen.
4. Die bisherige gestreamte ACK-TTS deaktivieren, damit keine doppelte
   Bestätigung gesprochen wird.
5. Falls Satellit oder Aktion nicht gefunden werden, ohne ACK normal
   fortfahren.

Lokale Home-Assistant-Aktionen erreichen `conversation.nanobot` nicht und
lösen daher keine Bestätigung aus.

## Vertrag für wake-freie Follow-up-Filterung

Die Entwicklungsversion `1.4.5-dev` veröffentlicht den Diagnosetextsensor
`Dialog turn marker` des ESPHome-Geräts. `0` bedeutet neutral oder unbekannt.
Während der Verarbeitung eines VAD-Turns lautet der Wert
`v1/<Sessionnonce>/<Sessiongeneration>/<Turnindex>`: Index `1` ist der initiale
Wake-Turn, Index `2` und höher sind mögliche wake-freie Folgeturns. Die Nonce
besteht aus vier zufälligen 32-Bit-Werten und wird bei Sessionstart neu erzeugt,
um Kollisionen auch nach Neustarts unwahrscheinlich zu machen. Die Generation
steigt bei jedem Sessionstart, der Index bei `on_stt_vad_end`. Vor jedem Assist-Lauf,
bei dessen Ende sowie bei Sessionstart, normalem Ende, Fehler und Neustart wird
`0` veröffentlicht. Über Neustarts wird nichts wiederhergestellt; bei
Überlauf bleibt der Marker neutral. Ein leerer, unbekannter oder nicht
verfügbarer Zustand ist ebenfalls neutral.

Der Sensorstand ist **kein Pipeline-Run-ID**: VAD-Ereignis und Sensorupdate
laufen asynchron über die Native API. Das Update kann erst nach Beginn der
Intent-Verarbeitung eintreffen; ein vorheriger Wert kann noch zwischengespeichert
sein. Eine Conversation-ID kann auch nach Sessionende wiederverwendet werden.
Deshalb darf die Bridge den Stand nicht allein anhand des aktuellen Werts,
eines Zeitfensters oder der Conversation-ID als Follow-up klassifizieren.
Sie muss Gerät, Session und aktuellen Pipeline-Lauf eindeutig korrelieren,
einen vollständig beobachteten Übergang vom initialen Turn zu jedem Folgeturn
nachweisen und fehlende, doppelte, verspätete oder widersprüchliche Ereignisse
sowie Neustarts und Verbindungsabbrüche verwerfen. Ohne diesen Nachweis ist
immer normal weiterzuleiten (fail-open). Die Firmware liefert derzeit keine
Pipeline-Run-ID; ob eine sichere Korrelation möglich ist, muss der gekoppelte
Bridge-Fix nachweisen. Bis dahin bleibt der Filter ausgeschaltet.

Nur nach lokalem Intent-/Sentence-Routing und vor ACK oder Remote-Anfrage darf
die Bridge einen eindeutig zugeordneten Folgeturn heuristisch verwerfen.
Sie ruft dafür am **selben** ESPHome-Gerät die Native-API-Aktion
`dialog_discard_follow_up` mit dem exakt beobachteten `marker` auf. Die Firmware
akzeptiert sie nur für die aktive Session und den noch aktuellen Index ab `2`;
ein veralteter Marker beendet keine neue Session. Nach Aufruf des Endpfads
veröffentlicht der Diagnosetextsensor `Dialog discard result` denselben Marker
als Bestätigung; bei Sessionstart und Neustart wird er auf `0` gesetzt. Die
Bridge muss eine neue passende Bestätigung abwarten, bevor sie das stille
Ergebnis abschließt. Eine fehlende oder verspätete Bestätigung ist kein Beweis,
dass der Stop ausgeführt wurde; das Timeout- und Abbruchverhalten ist im
Bridge-Fix zu testen. Die Aktion verwendet den normalen stillen Endpfad mit
orangefarbenem Abschlussimpuls, ohne Timeout-Ton.
Ein `continue_conversation=false` allein stoppt den Continuous-Modus nicht.
Die Bridge muss zusätzlich ein stilles Ergebnis ohne ACK, Nanobot-Event,
LLM-Aufruf, TTS oder Notification liefern. Die korrekte Reihenfolge, die
Latenzgrenze und das Zusammenspiel mit der Aktion müssen durch Bridge- und
Pipeline-Tests sowie gemeinsame Hardwarevalidierung nachgewiesen werden.

Der Filter wird in der Bridge über `followUpFilter` (`off`, `heuristic` oder
`heuristic+llm`) und die zugehörigen Grenzwerte konfiguriert. Bis zur
gemeinsamen Validierung ist `off` erforderlich. Insbesondere müssen echte
Antworten auf Rückfragen erhalten bleiben; die bestehende exakte `Ciao`-
Exit-Logik wird nicht verändert.

## Schutz gegen TTS-Selbsthören

ESPHome 2026.10.0 enthält noch den bekannten Playback-Start-Race aus
`esphome/home-assistant-voice-pe#621`. Deshalb vendort dieses Repository eine
lokale Kopie der ESPHome-Komponente `voice_assistant` auf Basis von PR
`#19408`, Commit `04caa3846f3e94b51dd2de3ca25c5d935aa992da`, mit den
dokumentierten lokalen Anpassungen.

Die Komponente:

- trennt den Timeout für Playback-Start vom Stall-Watchdog,
- wartet bis zu fünfzehn Sekunden auf den Wiedergabestart,
- hält `RESPONSE_FINISHED`, solange die eigene Antwort noch abgespielt wird,
- öffnet das Mikrofon erst nach dem tatsächlichen Ende der Antwort,
- erlaubt weiterhin das Stoppen einer spät gestarteten Antwort.

Die Herkunft und der genaue Commit sind in
`custom_components/voice_assistant/README.md` dokumentiert.

## Grenzen

- Kein Barge-in: Normale Wake Words werden während einer aktiven Session
  ignoriert. `Stop` beendet die Session, startet aber keinen neuen Turn.
- `Stop` ist das einzige lokale Sleep-Word-Modell. `Stopp`, `Tschüss`, `Tschüs`,
  `Ciao` und die weiteren Exit-Phrasen werden erst im erkannten STT-Text geprüft
  und sind daher keine garantierten lokalen Wake-Word-Erkennungen.
- Die Standard-VAD von Home Assistant bestimmt Sprachbeginn und Sprachende.
- Die Firmware kann nicht garantieren, dass STT-basierte Exit-Phrasen den
  Remote-Agenten nie erreichen; dafür wäre ein eigenes lokales Sleep-Word-
  Modell nötig.
- Das Beenden schließt das Mikrofon und den Continuous Mode. Home Assistants
  satellitenseitige Chat-Session kann die Conversation-ID noch bis zu fünf
  Minuten behalten; Home Assistant stellt derzeit keinen Reset-Hook für die
  Firmware bereit.
- Die lokale Remote-Bestätigung funktioniert erst, wenn die jeweilige
  Conversation-Agent-Integration den API-Hook aufruft.
- Eine Voice PE identifiziert nicht die sprechende Person. Alle Personen in
  Hörweite handeln mit den Rechten des in Home Assistant konfigurierten
  Voice-Benutzers.

## Build und Rollback

Push- und Pull-Request-CI führt ausschließlich YAML-Lint und Contract-/Unit-
Tests aus. Erst `release.published` kompiliert mit dem gepinnten offiziellen
ESPHome-Workflow genau die Standardvariante für das 16-MB-Gerät. Das Release
enthält das verifizierte OTA-/Factory-Paar, die Standard-YAML- und Source-
Dateien, Metadaten und gemeinsame SHA-256-Prüfsummen. Nanobot prüft diese
Artefakte lokal, kompiliert aber nicht.

Die Custom Firmware deaktiviert weiterhin den offiziellen HTTP-Updater. OTA
über ESPHome und USB bleiben erhalten. Vor einem Flash müssen der erfolgreiche
Release-Build und Asset-Check, ein bekannt gutes OTA-Rollback-Image und der
offizielle USB-Recovery-Pfad geprüft sein.

Der Timeout-Ton, die STT-Normalisierung, die Lautstärkeanpassung und der
einstellbare Timeout sind mit Contract-Tests geprüft, aber noch **nicht
hardwarevalidiert**. Zu prüfen sind insbesondere die
Unterstützung des WAV-Artefakts im lokalen Audio-Pfad, die hörbare Lautstärke,
einmalige Wiedergabe ohne Abschneiden sowie das Zusammenspiel mit dem
orangefarbenen Impuls. Bei Problemen nach einer ausdrücklich freigegebenen
Installation Firmware und Bridge gemeinsam auf das vorherige, bekannte gute
Versionspaar zurückrollen; falls OTA nicht verfügbar ist, den offiziellen
USB-Recovery-Pfad aus `docs/ota-flashing.md` verwenden.

**Diese Dokumentation erteilt keine Flash-Freigabe. Das Produktionsgerät in
der Küche darf erst nach ausdrücklicher Zustimmung aktualisiert werden.**
