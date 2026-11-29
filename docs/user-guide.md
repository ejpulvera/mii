# User guide

MII sorts screening mammograms into **High**, **Intermediate** and **Low** reading priority and shows which
regions most influenced each score. It is decision support only: every case is still read by a radiologist,
and the radiologist makes the final call. Patient records hold a pseudonymous code and a birth year only.

## Signing in

Open the MII address your administrator gave you and sign in with your clinic e-mail and password.

- Passwords are 12 to 128 characters long. There are no other rules, so a long phrase works well.
- After 5 wrong passwords the account locks. Ask an administrator to unlock it.
- After 15 minutes without activity MII signs you out and says so on the sign-in page. Unsaved work in an
  open dialog is lost, so save an override before you step away.
- Each role opens on its own home screen. Technologists open **New case**, radiologists the **Worklist**,
  administrators **Administration** and model developers **Model versions**.

| Screen | Technologist | Radiologist | Administrator | Model developer |
|---|:-:|:-:|:-:|:-:|
| New case, upload, run analysis | ✓ | | | |
| Worklist | ✓ (no results) | ✓ | | |
| Case result, review, report | | ✓ | | |
| History | | ✓ | ✓ | |
| Model card | ✓ | ✓ | ✓ | ✓ |
| Administration | | | ✓ | |
| Model versions | | | | ✓ |

## Technologist: registering a case

1. Open **New case**.
2. Enter the patient code in the form `PT-YYYY-NNNN`. Never type a name or a PhilHealth number: MII
   refuses anything that looks like one.
3. Enter the birth year, the exam date, the referring clinic or screening site, and the breast density if
   it is known.
4. Click **Create case and add images**.
5. Upload the four views: R-CC, L-CC, R-MLO and L-MLO. DICOM, PNG and JPEG are accepted, up to 50 MB each.
   - Each file is checked as it arrives. The short side must be at least 896 px, and DICOM tags must match
     the slot. A failed check says why. Use **Remove** and upload the right file.
   - A breast with only one view can still be analysed. It is marked "one view".
   - DICOM files are stored without patient identifiers, and every file is encrypted.
6. Click **Run analysis**. Each breast takes about 10 to 30 seconds. The page shows **Analysis completed**
   when both breasts are scored. If the analysis service is unavailable, MII retries 3 times and then shows
   the reason and a **Try again** button.

Everything can be done with the keyboard. Tab moves between fields and buttons, and Enter on an
**Add** button opens the file picker.

## Radiologist: the worklist

The worklist shows analysed cases awaiting a read, worst first:

- High, then Intermediate, then Low.
- Within each tier, higher probability first.
- 50 rows per page, with **Previous 50** and **Next 50** buttons.

Low cases are never hidden. They are routine, and they must still be read.

- The stat cards count cases awaiting a read in each tier.
- Filter by tier, status (awaiting read, reviewed, all), date, or search by case or patient code.
- The **▲ N High unread** badge in the header counts High cases nobody has read yet. A notice appears when a
  new one arrives, within about 10 seconds.

| Key | Action |
|---|---|
| J / K | next / previous case |
| Enter | open the selected case |
| ? | list all shortcuts |

## Radiologist: reading a case

The viewer keeps the mammogram on a neutral dark background. The heat-map shows the regions that most
influenced the score. It is not a lesion outline and not proof of a finding.

| Key | Action |
|---|---|
| H | heat-map on or off (opacity slider beside it) |
| + / − | zoom in or out (1 to 4×) |
| 1–4 | switch views (or click a thumbnail) |
| R | reveal the result now (read-then-reveal mode) |
| A | accept the model's tier |
| O | override the tier |

Next to the image, the panel shows:

- the case tier, which is the higher of the two breasts' tiers;
- the calibrated probability against the two thresholds;
- the other breast's result;
- each CNN's share of the score;
- the number of features used and the model version.

**Read-then-reveal** is a personal setting. When it is on, the result stays hidden for 10 seconds (or until
you press R), so you form your own impression first. This counters automation bias.

**Accept** records that you agree with the tier. **Override** asks for:

- your tier, which must differ from the model's;
- a BI-RADS category;
- a reason of at least 10 characters.

Lowering a High case to Low asks you to confirm. Both decisions go to the audit log. After a decision, the
next case awaiting a read opens.

## Radiologist: the report

After a decision, **Report (PDF)** opens the report screen:

1. Write your impression.
2. Choose what to include.
3. Click **Sign and save PDF**.

The PDF includes the case and patient codes, the tier, your decision, each breast's result, the images with
heat-map overlays, your impression, the model version and thresholds, and the statement "Decision support
output. The final interpretation is the radiologist's. Not a diagnosis." It is signed with your name, stored
encrypted, and every download is recorded.

## History and model card

**History** lists finalised cases with the model's tier, the reader's tier and whether they agreed. You can
search by case code, patient code or case ID, and filter by period, agreement and reader. The side card
shows agreement and how often readers raised or lowered the tier. Click a case to see its audit trail.

**Model card** describes the active model:

- what it was trained on and how it works;
- its test results;
- its thresholds;
- its limitations, including that it was trained on scanned film (CBIS-DDSM) and is not validated on
  Filipino screening populations.

## Accessibility

- Every screen works with the keyboard alone.
- Every screen has a page language and labelled controls, and its text colours meet WCAG 2.1 AA contrast
  (4.5:1).
- Tiers always use a word, a shape and a colour: ▲ High, ◆ Intermediate, ● Low. Colour is never the only
  signal.
- Animations are turned off when your system asks for reduced motion.
- The font is Atkinson Hyperlegible, chosen for readability.
