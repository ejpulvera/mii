Feature: Analysis of a submitted case (FR-07, FR-10, FR-11, FR-24; TC-07, TC-10, TC-11, TC-24)
  A ready case is queued, each breast is scored once with its views together, and the case gets the
  higher of its breasts' tiers. Only a validated model version may score patients.

  Background:
    Given a validated active model "mii-cbis-3.0"
    And a ready case with "R-CC, R-MLO, L-CC" uploaded

  Scenario: A submitted case is queued, then completed with one result per breast
    When the technologist runs the analysis
    Then the case status was "queued" before the worker ran
    And the case status is "completed"
    And the right breast has probability 0.9289, tier "High" and 2 views
    And the left breast has probability 0.1221, tier "Low" and 1 view
    And the case tier is "High"
    And every analysed image has a stored heat-map overlay
    And the uncalibrated probability is stored for audit

  Scenario: A failure is retried up to 3 times, then flagged
    Given the inference service fails 4 times
    When the technologist runs the analysis
    Then the inference service was called 4 times
    And the case status is "failed"
    And the case shows the reason "warming up"

  Scenario: A temporary failure is retried and succeeds
    Given the inference service fails 2 times
    When the technologist runs the analysis
    Then the case status is "completed"

  Scenario: An unvalidated bundle never scores a patient
    Given the inference service now runs "mii-cbis-3.1"
    When the technologist runs the analysis
    Then the case status is "failed"
    And the case shows the reason "the active validated version is mii-cbis-3.0"
    And the inference service was called 1 time
    And no breast results are stored

  Scenario: A bundle that fails its golden set is rejected
    Given the inference service now runs "mii-cbis-3.1"
    And its golden set does not reproduce
    When a model developer validates the service's bundle
    Then the bundle is rejected
    And "mii-cbis-3.0" is still the active version

  Scenario: Rolling back re-activates the previous version
    Given the inference service now runs "mii-cbis-3.1"
    And a model developer validated the service's bundle
    When the service is rolled back to "mii-cbis-3.0" and it is re-activated
    Then "mii-cbis-3.0" is the active version
    And the technologist can run the analysis to completion
