# User guide

MII sorts screening mammograms into **High**, **Intermediate** and **Low** reading priority and shows which
regions most influenced each score. It is decision support only: every case is still read by a radiologist,
and the radiologist makes the final call. Patient records hold a pseudonymous code and a birth year only.

## Finding your way

Every screen follows the wireframes in the SRS (W1–W10):

- On the left, a sidebar holds your screens. The number next to **Worklist** counts High cases nobody has
  read yet. Below the screens are the decision-support note, your name and **Sign out**.
- On a narrow window or a tablet, the sidebar folds away behind the menu button at the top.
- Each screen's title and subtitle sit at the top, with its main action on the right.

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
4. Click **Save draft**. The case keeps its code and the **Mammograms** panel opens.
5. Drop each view on its tile, or click the tile to browse: R-CC, L-CC, R-MLO and L-MLO. DICOM, PNG and JPEG
   are accepted, up to 50 MB each. Each tile shows the image you uploaded, so you can see that it is the
   right view.
   - Each file is checked as it arrives. The short side must be at least 896 px, and DICOM tags must match
     the slot. A failed check says why. Use **Remove** and upload the right file.
   - A breast with only one view can still be analysed. It is marked "one view".
   - DICOM files are stored without patient identifiers, and every file is encrypted.
6. Click **Run analysis**. The analysis screen (W4) shows each step as it finishes. Each breast takes about
   10 to 30 seconds, and you can leave the page. When it says **Analysis completed**, click
   **Register next case**. If the analysis service is unavailable, MII retries 3 times and then shows the
   reason and a **Try again** button.

Everything can be done with the keyboard. Tab moves between fields and buttons, and Enter on a
tile opens the file picker.

## Radiologist: the worklist

The worklist shows analysed cases awaiting a read, worst first:

- High, then Intermediate, then Low.
- Within each tier, higher probability first.
- 25 rows per page, with **Previous 25** and **Next 25** buttons.
- Click a stat card or a tier chip to show only that tier; click it again to show all.

Low cases are never hidden. They are routine, and they must still be read.

- Filter by tier, status (awaiting read, reviewed, all), date, or search by case or patient code.
- The stat cards count the cases in each tier that match the status, date and search filters, so they always
  add up to the list. **All N** on the first chip is the same total. The numbers refresh every 10 seconds.
- The highlighted row is the one Enter opens. J and K move the highlight, scrolling to the next page when
  needed.
- The **▲ N High unread** badge in the header counts High cases nobody has read yet. A notice appears when a
  new one arrives, within about 10 seconds.

| Key | Action |
|---|---|
| J / K | next / previous case |
| Enter | open the selected case |
| ? | list all shortcuts |

The shortcuts work after you click a chip, a stat card or a filter list. They pause while you type in the
search box or a form, and while a dialog or a drop-down list is open.

## Radiologist: reading a case

The viewer keeps the mammogram on a neutral dark background. The heat-map shows the regions that most
influenced the score. It is not a lesion outline and not proof of a finding.

| Key | Action |
|---|---|
| H | heat-map on or off (opacity slider beside it) |
| + / − | zoom in or out (1 to 4×) |
| 1–4 | switch views (or click a thumbnail) |
| R | reveal the result now (read-then-reveal mode) |
| A | accept the model's tier (after choosing your BI-RADS category) |
| O | override the tier |
| ? | list all shortcuts |

Next to the image, the panel shows:

- the case tier, which is the higher of the two breasts' tiers;
- the calibrated probability against the two thresholds;
- the other breast's result;
- each CNN's share of the score;
- the number of features used and the model version.

**Read-then-reveal** is a personal setting. When it is on, the result stays hidden for 10 seconds (or until
you press R), so you form your own impression first. This counters automation bias.

Every decision records your own BI-RADS category, so each case in History has the radiologist's
classification next to the model's tier. Choose it in **Your BI-RADS category** first: **Accept tier** stays
disabled until you do, and pressing A without one opens the list.

**Accept** records that you agree with the tier, with your BI-RADS category. **Override** asks for:

- your tier, which must differ from the model's;
- a BI-RADS category (filled in with the one you already chose);
- a reason of at least 10 characters.

Lowering a High case to Low asks you to confirm. Both decisions go to the audit log. After a decision, the
next case awaiting a read opens.

## Radiologist: the report

After a decision, **Generate report (PDF)** opens the report preview. The preview is laid out as the PDF
will be:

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
