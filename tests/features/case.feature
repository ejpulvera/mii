Feature: Pseudonymised case registration (FR-04; TC-04)
  A technologist registers a case with a pseudonymised code, birth year, exam date and clinic.
  Names and PhilHealth numbers never reach the database.

  Background:
    Given a technologist is signed in

  Scenario: A valid case gets a unique ID
    When they register "PT-2026-0187" born 1970, exam "2026-11-20" at "Cebu screening site 2"
    Then a case is created with a code like "C-XXXXXX"
    And the case status is "draft"

  Scenario Outline: Direct identifiers are refused
    When they register "<code>" born 1970, exam "2026-11-20" at "Cebu screening site 2"
    Then registration is refused with "<message>"

    Examples:
      | code           | message                 |
      | Maria Santos   | looks like a name       |
      | 12-345678901-2 | PhilHealth              |
      | PT-26-187      | format PT-YYYY-NNNN     |

  Scenario: The same patient code must keep the same birth year
    Given they registered "PT-2026-0187" born 1970, exam "2026-01-10" at "Cebu screening site 2"
    When they register "PT-2026-0187" born 1971, exam "2026-11-20" at "Cebu screening site 2"
    Then registration is refused with "different birth year"

  Scenario: An exam date in the future is refused
    When they register "PT-2026-0187" born 1970, exam "2099-01-01" at "Cebu screening site 2"
    Then registration is refused with "future"
