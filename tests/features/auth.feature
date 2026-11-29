Feature: Sign-in and account lockout (FR-01, FR-03; TC-01, TC-03)
  Clinic staff sign in with e-mail and password. Errors never say which field was wrong.

  Background:
    Given a radiologist account "r.santos@clinic.example" with password "correct horse battery"

  Scenario: Valid sign-in opens the role's home screen
    When someone signs in with "r.santos@clinic.example" and "correct horse battery"
    Then sign-in succeeds
    And the home screen is "worklist"

  Scenario: E-mail is not case-sensitive
    When someone signs in with "  R.Santos@Clinic.Example " and "correct horse battery"
    Then sign-in succeeds

  Scenario Outline: Invalid sign-in shows one generic error
    When someone signs in with "<email>" and "<password>"
    Then sign-in fails with the generic message

    Examples:
      | email                   | password              |
      | r.santos@clinic.example | wrong password here   |
      | nobody@clinic.example   | correct horse battery |

  Scenario: The account locks after 5 wrong passwords; the 6th attempt is refused and logged
    When someone enters a wrong password 5 times for "r.santos@clinic.example"
    Then the account "r.santos@clinic.example" is locked
    When someone signs in with "r.santos@clinic.example" and "correct horse battery"
    Then sign-in fails with the generic message
    And the audit log has 1 "sign_in_refused" row

  Scenario: An administrator unlocks the account
    Given someone entered a wrong password 5 times for "r.santos@clinic.example"
    When an administrator unlocks "r.santos@clinic.example"
    And someone signs in with "r.santos@clinic.example" and "correct horse battery"
    Then sign-in succeeds

  Scenario: A successful sign-in resets the failure count
    When someone enters a wrong password 4 times for "r.santos@clinic.example"
    And someone signs in with "r.santos@clinic.example" and "correct horse battery"
    And someone enters a wrong password 4 times for "r.santos@clinic.example"
    Then the account "r.santos@clinic.example" is not locked

  Scenario: A deactivated account cannot sign in
    Given the account "r.santos@clinic.example" is deactivated
    When someone signs in with "r.santos@clinic.example" and "correct horse battery"
    Then sign-in fails with the generic message
