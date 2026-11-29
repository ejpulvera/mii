Feature: Triage tiers and worklist order (FR-10, FR-12)
  The worklist puts the riskiest mammograms first but never hides a case.

  Background:
    Given the active model has thresholds t_low 0.165 and t_high 0.504

  Scenario Outline: Tier boundaries
    Given an analysed case with probability <p>
    Then its tier is <tier>
    And the tier is shown with a <shape> icon

    Examples:
      | p     | tier         | shape    |
      | 0.164 | Low          | circle   |
      | 0.165 | Intermediate | diamond  |
      | 0.503 | Intermediate | diamond  |
      | 0.504 | High         | triangle |

  Scenario: Low-tier cases stay on the worklist
    Given analysed cases with probabilities 0.06, 0.91 and 0.44
    When the radiologist opens the triage worklist
    Then the tiers appear in the order High, Intermediate, Low
    And all 3 cases are visible
