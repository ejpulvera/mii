Feature: Triage worklist (FR-12 to FR-14; TC-12 to TC-14)
  Worst first, then probability; Low cases are never hidden; new High cases are announced.

  Background:
    Given analysed cases:
      | code         | right  | left   |
      | PT-2026-0101 | 0.06   |        |
      | PT-2026-0102 | 0.91   | 0.12   |
      | PT-2026-0103 |        | 0.44   |
      | PT-2026-0104 | 0.78   |        |
      | PT-2026-0105 | 0.30   | 0.20   |

  Scenario: Seeded worklist order
    When the radiologist opens the worklist
    Then the cases appear in the order PT-2026-0102, PT-2026-0104, PT-2026-0103, PT-2026-0105, PT-2026-0101
    And the tiers are High, High, Intermediate, Intermediate, Low
    And the probabilities are 0.91, 0.78, 0.44, 0.30, 0.06

  Scenario: Filters return the matching subset quickly
    When the radiologist filters by tier "Intermediate"
    Then only PT-2026-0103, PT-2026-0105 are listed
    And the filter took under 2 seconds

  Scenario: A reviewed case leaves the awaiting-read list but is still found
    Given the radiologist accepted PT-2026-0102
    When the radiologist opens the worklist
    Then PT-2026-0102 is not listed
    When the radiologist filters by status "Reviewed"
    Then only PT-2026-0102 is listed

  Scenario: High cases are counted for the badge
    Then the High badge shows 2
    Given another case PT-2026-0106 is analysed as High
    Then the High badge shows 3
