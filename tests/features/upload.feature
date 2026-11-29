Feature: Mammogram upload and quality check (FR-05, FR-06; TC-05, TC-06)
  DICOM, PNG and JPEG up to 50 MB are accepted per view. Every image is checked before analysis.

  Background:
    Given a technologist is signed in
    And a registered case

  Scenario Outline: Accepted file types
    When they upload a <kind> image of 896 x 1152 px as "R-CC"
    Then the "R-CC" image passed the check
    And the stored file is encrypted

    Examples:
      | kind  |
      | PNG   |
      | JPEG  |
      | DICOM |

  Scenario: Other file types are refused with a message
    When they upload a PDF as "R-CC"
    Then the upload is refused with "not DICOM, PNG or JPEG"

  Scenario: A file of 50 MB plus 1 byte is refused
    When they upload a PNG of 50 MB plus 1 byte as "R-CC"
    Then the upload is refused with "larger than 50 MB"

  Scenario: A breast with only one view is accepted and flagged
    When they upload a PNG image of 896 x 1152 px as "R-CC"
    Then the case status is "ready"
    And the right breast is flagged "one view"

  Scenario Outline: A failing image blocks analysis until it is replaced
    When they upload <problem> as "R-CC"
    Then the "R-CC" image failed the check with "<message>"
    And the case status is "draft"
    When they upload a PNG image of 896 x 1152 px as "R-CC"
    Then the case status is "ready"

    Examples:
      | problem                          | message                |
      | a PNG image of 800 x 1152 px     | at least 896           |
      | a truncated PNG                  | could not be opened    |
      | a DICOM tagged "L" "CC"          | tagged L               |
      | a DICOM with burned-in text      | burned into the image  |

  Scenario: DICOM files are stored without patient identifiers
    When they upload a DICOM image of 896 x 1152 px as "R-CC"
    Then the stored DICOM has no patient name, ID, birth date, institution or private tags

  Scenario Outline: The same file in two slots is caught
    When they upload a PNG image of 896 x 1152 px as "R-CC"
    And they upload the same file as "<second>"
    Then the "<second>" image failed the check with "same as the R-CC image"
    And the case status is "draft"

    Examples:
      | second |
      | R-MLO  |
      | L-CC   |
