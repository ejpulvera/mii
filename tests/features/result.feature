Feature: Result shown to the radiologist (FR-16; TC-16)
  Every field on the result matches the stored analysis.

  Scenario: Stored result fields
    Given an analysed case PT-2026-0201 with right 0.9289 and left 0.1221
    Then the right breast result is probability 0.9289, tier "High", 2 views, 96 features, model "mii-cbis-3.0"
    And the CNN shares are DenseNet121 0.42, EfficientNetB3 0.38, ResNet50 0.20
    And the case tier is "High" and the worklist probability is 0.9289
