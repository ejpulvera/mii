Feature: Administration (FR-22, FR-23; TC-22, TC-23)

  Background:
    Given administrators "a1@clinic.example" and "a2@clinic.example"
    And a radiologist "r@clinic.example"
    And a validated active model with thresholds 0.165 and 0.504

  Scenario: A role change applies at the user's next request
    When "a1@clinic.example" changes "r@clinic.example" to "technologist"
    Then the next request by "r@clinic.example" is treated as "technologist"
    And the change is in the audit log

  Scenario: A deactivated user is signed out at the next request
    When "a1@clinic.example" deactivates "r@clinic.example"
    Then the next request by "r@clinic.example" is signed out
    And "r@clinic.example" cannot sign in

  Scenario: The last administrator can't be removed
    Given "a2@clinic.example" is deactivated by "a1@clinic.example"
    When "a1@clinic.example" changes "a1@clinic.example" to "radiologist"
    Then the change is refused with "last active administrator"

  Scenario: A threshold change stays inactive until a second administrator approves
    When "a1@clinic.example" proposes thresholds 0.150 and 0.480
    Then the active thresholds are still 0.165 and 0.504
    When "a1@clinic.example" tries to approve it
    Then the decision is refused with "second administrator"
    When "a2@clinic.example" approves it
    Then the active thresholds are 0.150 and 0.480
    And both administrators are in the audit log for the change

  Scenario: Approved thresholds decide the tier of new analyses
    Given "a1@clinic.example" proposed thresholds 0.150 and 0.480 and "a2@clinic.example" approved them
    When a breast scoring 0.49 is analysed
    Then its tier is "High"
