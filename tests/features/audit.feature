Feature: Append-only audit log (FR-20; TC-20)
  Every action writes exactly one audit row, and no row can be changed or removed.

  Scenario: Each scripted action writes exactly one audit row
    Given an empty audit log
    When an administrator creates the account "t.cruz@clinic.example"
    Then the audit log has 1 "create" row
    When someone signs in with "t.cruz@clinic.example" and "a long technologist password"
    Then the audit log has 1 "sign_in" row
    When someone signs in with "t.cruz@clinic.example" and "not the password"
    Then the audit log has 1 "sign_in_failed" row
    And the audit log has 3 rows in total

  Scenario: Audit rows cannot be edited or deleted
    Given an audit row exists
    Then changing the row is rejected by the database
    And deleting the row is rejected by the database
