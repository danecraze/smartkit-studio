# Changelog

## 0.29 – memory planner fixes
- **The whole memory is used.** Before, every type stopped at its best setting (e.g. snare 16 × 5, toms 10 × 3,
  hi-hat 5 layers) and the rest of the memory stayed empty – a kit with mono cymbals could stop near 120 of
  190 MB. Now, in Auto mode, left-over memory goes to: 1) the whole decay of every sound (tails to -96 dB),
  2) stereo for sounds recorded in stereo that were made mono only to save memory (cymbals first; types set to
  'mono' stay mono), 3) more velocity layers, up to the different samples the plugin has (hi-hats stay at 5 per
  pedal position; round robins stay as they were). The log says what the left-over memory was used for, and
  when memory is still unused because the recordings hold nothing more.
- **Hi-hat openings are no longer left out.** From 0.21 to 0.28 a hi-hat kept at most 5 pedal positions (closed + 4
  open), so Superior Drummer's open 3 was dropped. Now every opening the plugin has is kept. New setting on step
  3 (Sound): "Hi-hat pedal positions" – every opening (default) or 5 like the factory hats.
## 0.28
- **A failed sample write no longer stops the build straight away.** Writing to an SD card (or through the module's
  USB) can be refused for a moment; SmartKit now tries each file up to 4 times (about 7 s). If it still fails, the
  error says why in plain words (drive gone, drive full, or the card / USB link dropped) and suggests building to a
  folder on the computer and copying the folders to the card with a card reader.

## 0.27
- **Hi-hats open smoothly.** Neighbouring pedal positions now overlap and the module fades between them
  (equal-power), like the factory hats: the most open blends 4 steps, the ones in between 6 each way, closed
  stays crisp. Before, SmartKit wrote no overlap, so the sound jumped from one opening to the next as the pedal
  moved. New setting **Hi-hat blend between openings** (Kit settings → Instruments on the card, advanced):
  6 = factory, 0 = the old hard switch, bigger = smoother. Rebuild a kit to get it.

## 0.26
- **Mono PA kit** tick box (Kit settings → Sound): every sound summed to mono and all pads centred, for a mono PA
  or one speaker. Half the memory per sample, so more velocity layers and round robins fit. Untick it to get your
  earlier stereo settings back.
- **Mono samples now reach full level.** The level was worked out from the stereo recording before left and right
  were summed, so wide sounds in mono (cymbals, hi-hats) ended up 3–10 dB below full level. The balance between
  the drums is unchanged.

## 0.25
- **The plugin window can stay open on step 2.** The small SmartKit box next to the plugin window has
  "Kit chosen – keep the plugin window open": SmartKit reads the kit and lists the sounds while the window stays
  open, so you can click its drums to check each sound and pad. Closing it later only checks whether the kit
  changed (then: press Find sounds). Not for plugins that play no sound while their window is open (Steven Slate
  Drums 5 in the second player).
- "Open / Close plugin window" button on step 2 too.

## 0.24
- **Sounds & pads: hi-hats in playing order** – bow tight, closed, open 1 … 5, bell, then edge closed, open 1 … 5,
  then pedal chick and foot splash (before: by MIDI note, which mixed them up).
- A faint line between instruments in the sounds list.

## 0.23
- **Simple | Advanced switch in the header**, next to File / View / Help, on every step (the View menu still
  has it too). The chosen one is lit in the accent colour.
- Renaming a sound (double-click / right-click → rename) no longer fails when its row is scrolled out of view.
- Tests: leftovers of closed test windows are cleaned up on the main thread (GitHub's Windows runner aborted).

## 0.22 – tidier window
- **Simple / Advanced view** (View menu). Simple shows what most kits need; Advanced shows every setting
  (recording, velocity curve, compressed sounds, card layout, pitch/filter/velocity per type, the memory
  table, the extra columns on step 2). Your choice is remembered.
- **Short help, details on demand.** Each step's help is one or two lines; the (i) next to it and next to every
  setting explains the rest when you point at it. Buttons have tips too.
- **Sources:** two boxes (Drum plugin / Your own samples); the loading bar only shows while loading; old notes
  removed (Audio Engine Inactive, "converted to 48 kHz").
- **Sounds & pads:** one toolbar, presets in the File menu, sounds listed in drum order (kick, snare, toms,
  hi-hat, cymbals), a count of sounds / ticked / in the kit, and a hint when the list is empty.
- **Kit settings** in sections: Where the kit goes, Sound, Memory planner (with a memory bar), and – in Advanced
  view – Recording and Instruments on the card. Shorter option names (saved settings are converted).
- **Module settings:** Level, Pan, Decay, Reverb and EQ/Comp in Simple view; Level defaults to 99; effect
  settings are greyed out while that effect is OFF.
- **Record & build:** a summary (sounds in the kit, still to record and how long, sample memory, where it goes)
  and a colour-coded log. One Stop button in the status bar while SmartKit works; progress bars only while working.
- **Kit memory** in the status bar on every step.

## 0.21
- **Memory planner: Auto or Semi-auto.** Auto = SmartKit's own plan (as before). Semi-auto = you set velocity
  layers, round robins and tail length (dB) per type of drum on the Settings tab; when the kit fits, every type
  gets exactly that, otherwise the lowest priorities are lowered first (logged, and shown in the memory plan).
- **Stereo position** (Settings): centred samples + the plugin's left/right on the pad pan (default – adjust the
  pan on the module like Level for loudness), exactly as the plugin plays it, or centred (pan 0).
- **Sample rate**: 44.1 kHz by default (the plugin's own rate, no resampling, ~8 % less memory); 48 kHz
  (like the factory samples) as an option. Resampled sounds still reach exactly 0 dBFS.
- **Hi-hat: 5 pedal positions** (closed + 4 open, like the factory hats). Plugins with more openings (SD3 tip
  open 1–5) get 4 spread-out openings (open 1, 2, 4, 5); fewer when the plugin has fewer.

## 0.20
- **Memory per type of drum.** Each type has its own upgrade ladder: snare the most layers and round robins
  (up to 16 × 5), kick fewer (up to 8 × 4), toms fewer round robins than the factory PowerStation kit
  (up to 10 × 3), hi-hat 4–5 velocity layers per pedal position, cymbals up to 6–7 layers with long tails –
  the last cymbal upgrades only lengthen the tails, bought when memory is left. The per-type priority on the
  Settings tab still decides who gets memory first.
- **Identical samples are recognised.** When a plugin plays the same sample at several velocities (only the
  level changes) SmartKit treats them as one sample and never uses it as a round robin of itself. The memory
  plan shows "different samples" per instrument.
- **Left stays left.** Mono samples get the pad pan the instrument had in the plugin's stereo mix (stereo
  samples keep their own left/right).
- **Recording default: every velocity** (127 hits per sound, every sample the plugin has; a saved setting is
  changed once). Record still adds only what is missing.

## 0.19
- **Velocity layers follow the plugin.** For plugin recordings the layers are now spread along the plugin's
  own velocity→loudness curve and each zone plays the hits recorded at those velocities. Before, the zones were
  spread by loudness: with a squashed (compressed) plugin mix, velocity 75 played a hit recorded at velocity
  ~29, about 20 dB quieter than the plugin – the main reason kits sounded quieter than factory kits.
- **Fewer, better layers** (closer to factory kits: 3–7 velocity groups with 2–4 round robins): the memory
  planner now gives every layer round robins and longer tails before adding layers (at most 14 layers × 4).
- **48 kHz samples** like the factory ones (plugin recordings are resampled; needs scipy, installed
  automatically in the background).
- Kit compressor defaults: threshold 0, output 0 dB (a saved setting is reset once).

## 0.18
- **Louder kits, like the factory ones.** Samples are now raised to **0 dBFS** (the loudest hit of every
  instrument at full scale – exactly like the Strike's own samples, so a SmartKit instrument sits at the same
  level in a factory kit); was −1 dBFS. In "keep the plugin's mix" mode the loudest instrument now gets pad
  **Level 99** (was 90, +4.3 dB). Together about 5 dB louder.
- Kit compressor output defaults to 0 dB (a saved −24 dB is reset once).
- **EQ/Comp per type** (Strike settings tab): tick which types go through the kit's EQ and compressor – e.g.
  kick, snare and toms compressed, cymbals left natural (pad setting "EQ/Comp send", like the factory kits).
- **More even velocity layers for compressed sounds.** "Compressed sounds" is now **Off** by default: velocity
  layers follow the loudness like every other sound, with no extra layers squeezed into the hard hits (they made
  some snares sound uneven). The old behaviour is still there as an option on the Settings tab.
- **Round robins from neighbouring velocities.** Plugins are now recorded at every 2nd velocity (64 velocities,
  1 take – the same recording time as before), and a layer's round robins are the hits of the nearest
  velocities (a slightly different stroke, never the same velocity twice), played exactly as the plugin played
  them – no level matching. Your saved "every 4th velocity, 2 takes" is switched over once.
- **Record only what's missing.** Sounds recorded before keep their hits; Record adds only the velocities /
  takes that are missing (e.g. the in-between velocities after going from every 4th to every 2nd).
- **Memory plan – samples per instrument** (Settings tab): a table with each instrument's velocity layers,
  round robins, samples, recorded hits, MB, tail cut and mono/stereo, from the recordings made so far –
  nothing is written.

## 0.17
- **Kick rim.** The kick jack's ring is a pad of its own on the Strike (pad K2H, MIDI note 37), so it can play
  any sound – e.g. an extra cymbal on a TRS Y-splitter. "Kick 2" is now called **Kick rim** in the pad lists.
- Suggestions put a second kick (GM note 35) on the kick rim when the kit has one.
- "Fill empty pad zones" no longer copies the kick onto the kick rim, so an unused rim stays silent.

## 0.16
- **Layer A and layer B.** The sounds list has a column for each layer of a Strike pad: click it to choose the
  pad(s). A sound can go on layer A, layer B or both; sounds on the same layer of a pad can still be combined
  into one instrument ("Share layer … (combine)"). Layer B gets its own type settings and mix level.
  The "Several sounds on one pad" setting is gone (old projects that used "Layer A + Layer B" are moved over).
- Pads are shown by name: "Crash 1 bow", "Tom 2 rim", "Hi-hat bow open 2" instead of C1B, T2R, H1B open 2.
- Lines between the columns of the sounds list.
- Strike names: toms and cymbals carry their number so they sit together in the module's list –
  `TM1HD`, `TM2RI`, `CR1ED`, `CR1BW`, `RD1BW`, `SP1ED`, `CN1ED` (was `TOMHD`, `CRSED` …).

## 0.15
- Plugin window: a small SmartKit panel floats beside it with **Kit chosen – back to SmartKit** and
  **Cancel – close without changes** (puts the kit back as it was). Both close the plugin window and bring
  SmartKit to the front. Closing the plugin window itself still counts as "kit chosen".
- Every pop-up (questions, warnings, errors) now uses SmartKit's theme instead of Windows' grey message boxes.
  File and folder pickers stay the normal Windows ones.

## 0.14.1
- `Install SmartKit Studio.bat`: installs the add-ons and makes a SmartKit Studio icon on the Desktop and in
  the Start menu (opens without a console window).

## 0.14
- Steven Slate Drums 5 now makes sound: it is silent in SmartKit's usual plugin player (pedalboard), so SmartKit
  runs it in a second player, DawDreamer, in a helper process (installed automatically the first time). Any
  other plugin that stays silent is tried in DawDreamer automatically. With DawDreamer the plugin window is for
  choosing the kit only (no live sound while it is open).
- Plugin window: you hear the plugin – drums clicked in its window play through the audio output chosen on
  step 3 (Windows default, or e.g. your Focusrite). The window can stay open while SmartKit is used (Find sounds
  re-reads the kit from it); close it or press the button again when the kit is chosen. Loading a plugin no
  longer freezes SmartKit's window (plugins now load on their own thread).
- After loading a kit SmartKit checks how the plugin makes sound (MIDI channel 1 or 10, fast or real-time
  playback) and uses that; no more waiting up to 3 minutes for a plugin that stays silent.
- Start window: create a new kit (name suggested) or open a saved one (newest first, with date and number
  of sounds). Also File → Open kit….
- Find sounds is instant when the kit layout is read from the plugin (Superior Drummer, EZdrummer, SSD5): the
  sounds are listed without playing them; ring time and level are measured with ▶ Play or while recording.
- Steven Slate Drums 5: the kit layout (drums, articulations, notes) is read from the plugin, like Superior
  Drummer – no scan of all 128 notes, with real names
  (Snare Rimshot, Hi-Hat Tip 2/5 Open …) and the right types, codes and hi-hat positions.
- Other plugins: the note scan tries each note once, then looks again only at the silent ones – much faster.
- Crash log (smartkit_errors.txt) is trimmed when it grows past 2 MB.

## 0.13
- New look: dark theme for dark studios (View → Light for daylight), step bar, dark title bar on Windows,
  help text that folds away (click WHAT TO DO). An `icon.ico` / `icon.png` next to the program is used as the
  window icon.
- The kit name sits in the header on every step: type to rename the kit, pick another kit from the list, or
  File → New kit. Shows how many sounds are in the kit.
- Clean up (File menu and step 5): after testing the kit on the module, move its recordings, Find-sounds test
  hits, a kit built into the project folder or the whole project to the Recycle Bin, with sizes shown.
- Levels → "Every instrument at full level, kit pads keep the plugin's mix": each instrument is raised to
  −1 dBFS and its kit pad Level is turned down by how much quieter it was in the plugin (loudest = Level 90, leaving room to turn it up on the module).
- The Strike's pad Level curve is built in, measured on a Strike Pro (fw 1.5): about 0.4 dB per step in the
  middle, Level 90 = −4.3 dB, 70 = −12.1 dB, 50 = −19.9 dB, 20 = −34.7 dB (see docs/STRIKE_FORMATS.md).
- App icon (window, taskbar and helper windows); popup menus (File / View / Help and right-click menus) drawn
  in the theme instead of Windows' light menus; "double-click to play" in the sound column heading.
- Safer names: kit, folder and file names can no longer be "." / ".." / empty or a reserved Windows name, so
  nothing is written outside the kit's folders; Clean up only works inside Projects.
- Step 5: **Record + build** records what still needs recording, then builds the kit.
- Pages scroll when the window is smaller than their content (Sources, Settings, Strike settings).
- Fixed: changing the kit name opened an empty project, so a kit made from a sample folder built nothing.
  A new kit name now renames the project and keeps its sounds, sources and recordings; Build kit explains
  when there is nothing to build.

## 0.12
- Sample sources – no plugin or recording needed: sample folders (converter names and plain pack names,
  left/right pairs, 44.1/96 kHz → 48 kHz), SFZ, Decent Sampler, Hydrogen kits, Strike instruments (`.sin`,
  hi-hats split into pedal positions) and long recordings cut into hits. Mix them with plugin sounds.
- Right-click a sample sound → Code (5 letters).

## 0.11
- Instrument folders `Instruments/<kit>/<TYPE>/…` (KICK, SNARE, TOM, HIHAT, CRASH, RIDE, SPLASH, CHINA, STACK,
  PERC) as default.
- Compressed sounds: detects where loudness stops rising, keeps ~⅓ of the velocity layers for the hard hits,
  maps zones to the source velocities and optionally gives back the loudness steps.

## 0.10
- Type-first 5-letter codes (`SNRHD`, `HHBO1`, `CRSED` …); hi-hat sample files carry their own articulation code.

## 0.9
- Articulation codes checked against Toontrack's key maps; type folders; settings save/load;
  "Instruments only"; sample files named with instrument, pedal position, velocity and take.

## 0.8
- Reads the plugin's e-drum MIDI map and plays each sound with a note that really reaches it.
- Leaves out articulations switched off in the plugin; factory splash byte; per-instrument gain option;
  default amp/pitch/filter/velocity and kit FX; done notification.

## 0.5 – 0.7
- 5-letter codes and real drum names from the Toontrack sound database, File menu, presets, memory
  priorities and mono/stereo per type, faster plugin start, log files.

## 0.1 – 0.4
- First versions: plugin host, recording, memory planner, `.sin` / `.skt` writer, hi-hat building.
