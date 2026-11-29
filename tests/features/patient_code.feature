Feature: Pseudonymised case registration (FR-04)

  Scenario: A valid code is accepted
    When the technologist enters the patient code "pt-2026-0187"
    Then the code is saved as "PT-2026-0187"

  Scenario Outline: Direct identifiers are refused with a helpful message
    When the technologist enters the patient code "<value>"
    Then the code is refused with a message containing "<message>"

    Examples:
      | value          | message              |
      | Maria Santos   | looks like a name    |
      | 12-345678901-2 | PhilHealth           |
      | PT-26-187      | format PT-YYYY-NNNN  |
