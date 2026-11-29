Feature: Accept or override (FR-17; TC-17)
  Accept is one action. An override needs a tier, a BI-RADS category and a reason; lowering High to Low asks to confirm.

  Background:
    Given an analysed High case PT-2026-0301

  Scenario: Accept in one action
    When the radiologist accepts it
    Then a review "accept" with reader tier "High" is stored with the reviewer and time
    And the case status is "reviewed"
    And the audit log records the review

  Scenario Outline: An override cannot be saved without all three fields
    When the radiologist overrides it with tier "<tier>", BI-RADS "<birads>" and reason "<reason>"
    Then the override is refused with "<problem>"
    And no review is stored

    Examples:
      | tier         | birads | reason                                      | problem             |
      |              | 4A     | Dense tissue overlap; not seen on MLO view. | Choose your tier    |
      | Intermediate |        | Dense tissue overlap; not seen on MLO view. | BI-RADS             |
      | Intermediate | 4A     |                                             | at least 10         |

  Scenario: A complete override is stored
    When the radiologist overrides it with tier "Intermediate", BI-RADS "4A" and reason "Dense tissue overlap; not seen on MLO view."
    Then a review "override" with reader tier "Intermediate" is stored with the reviewer and time

  Scenario: Lowering High to Low needs confirmation
    When the radiologist overrides it with tier "Low", BI-RADS "2" and reason "Benign calcifications, stable since 2024."
    Then the override is refused with "needs confirmation"
    When the radiologist confirms lowering it with tier "Low", BI-RADS "2" and reason "Benign calcifications, stable since 2024."
    Then a review "override" with reader tier "Low" is stored with the reviewer and time

  Scenario: A case is reviewed only once
    Given the radiologist accepts it
    When the radiologist accepts it again
    Then the review is refused with "already been reviewed"
