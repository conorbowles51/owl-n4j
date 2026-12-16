# Installing Loupe and the triage tool, and the first case

For the person at the machine. Work from top to bottom. Each step says what to type, what you see when it works, and
what to do when it does not.

**Two rules for the whole day**

1. **No evidence drive touches this machine before step 5.** Linux desktops open a plugged-in drive by
   themselves, and that changes it. Step 3 turns this off.
2. **When a step stops, read its last lines.** They name the problem and the next action. Every command here can be
   run again: it does only what is missing.

You need: the install package (from the private link, or on a USB disk), an activation code, a hardware write-blocker,
an administrator password for the machine, the internet (for Docker, the activation, and any model or driver that is
missing), and a notebook for who handled which drive and when.

| Step | Time |
|---|---|
| 1. Check the machine | 2 minutes |
| 2. Fix what it names | depends |
| 3. Install | TIME_INSTALL |
| 4. Try it on the practice evidence | TIME_TEST |
| 5. Copy the drives | about 2 hours per TB on a fast hard disk (estimate, not measured) |
| 6. Triage | depends on the files; step 4 prints this machine's speed |
| 7. Look at the results | |
| 8. Import into Loupe | |

## 1. Check the machine

**By the private link:** paste the command we sent into a terminal. It downloads one file and unpacks it. If the
connection breaks, paste it again: it goes on where it stopped. The link works for one machine, once, for a few days.

**On a USB disk:** plug it in (it is not evidence) and copy its `loupe-install` folder to the machine.

Then go into the folder:

```
cd loupe-install
```

```
sudo bash preflight.sh --evidence-gb 4000
```

Put the total size of the drives you will copy, in GB, in place of 4000. This changes nothing on the machine.

**It works when** the last lines say `READY`. Lines marked `CHECK` are things to know; most are solved by the install.

**`NOT READY`:** fix each line marked `STOP`, using the words under it, and run it again.

## 2. Fix what it names

| It says | Do this |
|---|---|
| Linux version | The install needs Ubuntu 24.04. Do not go on with another version. |
| ROCm sees 1 of 2 cards, or none | See *A card is missing* below. |
| Not enough space | Use a larger disk: add `--data /path/on/that/disk` to the commands of steps 1 and 3. The other commands then know it. |
| Model not here, or part of it is missing | `ollama pull NAME`, with the name it printed. |
| Another version of a model | Tell us before you go on. Results name the version that made them. |
| Does not reach the activation server | A firewall blocks it. Try another network, such as a phone's hotspot. |

## 3. Install

```
sudo bash install.sh
```

It checks that every file in the folder is the one we made, prepares the machine, loads the programs, finds the
models, and asks for the **activation code**. It stops the machine's own Ollama service, because Loupe runs the same
models itself, one set per card.

First compare the key it prints (`Signed with key ...`) with this one: `SIGNING_KEY`. If they differ, stop and call us.

**It works when** the last line says `FINISHED`. Above it are the licence number and its end date, the address of
Loupe, and the administrator's password. Write the password down now: it is shown once.

**`RESTART this machine now`:** restart, then run the same command again.

**`STOPPED at step ...`:** the words after it say what to fix. Then run the same command again.

## 4. Try it on the practice evidence

The install ends with this test. To run it again:

```
sudo bash install.sh --only test
```

It triages two small invented drives, imports the result into a case called *Practice*, and counts how many of the
planted items it found. It prints the speed of each model on this machine.

**It works when** it says `PASSED`. Open Loupe at the address the install printed, sign in, and open *Practice*. Under
**Evidence**, click a file: **From triage** shows the drive, the path and why it was picked.

**`NOT PASSED`:** do not start on the real drives. Send us the report it names. It holds practice data only.

## 5. Copy the drives

Work only on copies. For each drive:

1. Write down the drive's make, serial number and condition, and who handed it over.
2. Connect it **through the write-blocker**.
3. Find its name by its size and model:

   ```
   sudo bash image-drive.sh --list
   ```

4. Copy it. Give it a short plain name, with no person's name in it:

   ```
   sudo bash image-drive.sh /dev/sdX laptop --examiner INITIALS
   ```

**It works when** it says `Copied and checked`. Write the printed hash in the notebook, unplug the drive, and put it
away. The copy is in `/var/lib/loupe/evidence-images`.

**It stops and says the drive is in use:** the machine opened it. Unplug it and write down the time. It may have been
changed, and the attorney needs to know.

**A drive does not read:** unplug it. Do not try again and again; a failing drive gets worse. A data recovery
laboratory can read what this machine cannot.

## 6. Triage

Write the brief first: one paragraph with the people, places, times and claims. Save it as a text file. The brief sets
the order of the results. It never hides a file: what speaks against it and what lies outside it come back in their own
groups.

The practice brief, `practice/briefs/accurate.yaml` in the install folder, shows the layout. Copy it and change the words.

```
sudo loupe-triage run first --brief brief.yaml laptop phone
```

`first` is the name of this run. `laptop` and `phone` are the names the copies got in step 5. Use as many as there are.

Leave it running; it can take days on large drives. To stop it, press Ctrl+C. The same command goes on where it was.
Before you leave it overnight, turn off automatic sleep in the machine's power settings.

**It works when** the last line names the report.

**If it stops and says a copy has changed:** do not use that run. Call us.

## 7. Look at the results

Open the report it names in a browser. It works with no internet. The first lines account for every file on the drives:
the counts per reason add up to the total.

Everything a model wrote is a suggestion to check, not a finding. Look at the file itself before relying on it.

## 8. Import into Loupe

Choose files in the report and save the selection, or take the first files of each group:

```
sudo loupe-triage send first --top 200
```

Run it again with another choice at any time. Files already in the case are not added twice.

Then in Loupe:

1. Open the case, or make one, and go to **Evidence**.
2. Choose **Upload**, then **From triage**, then **Import** beside the bundle.

**It works when** it says `Finished`. The files are then read in triage order, the highest first, and you can start on
those while the rest are read.

**Refused files** are listed with the reason. A refused file has changed since triage, or is missing from the bundle.
Make the bundle again and import it: files already in the case are not added twice.

**`Stopped`:** choose **Continue**.

## When something is wrong

**A card is missing.** Run `lspci -d 1002:`. Two large cards should be listed. If one is not, turn the machine off and
check its seat and its power cables. If both are listed but `rocminfo` shows fewer, run
`sudo usermod -aG render,video $USER`, sign out and in, and look again. If that does not help, restart.

**Loupe says it is locked.** It says why; `sudo loupe licence status` shows the dates and the offline time left. *Could not renew since ...*: connect the machine to the internet and wait a
few minutes. *The licence ended*: call us; your case files are untouched. *This licence belongs to another machine*:
call us.

**Loupe does not open.** `sudo loupe start`, then `sudo loupe health`. The last command names the part that does not answer.

**The disk is full.** Imports and triage stop by themselves and can be continued. Free some space, or call us. Delete
nothing in `/var/lib/loupe` by hand.

**What to send us.** `/var/log/loupe-install.log` and the preflight report. They hold no case data. Never send us a
drive copy, a triage report or a screenshot of a case.
