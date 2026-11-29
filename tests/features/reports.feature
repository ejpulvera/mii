Feature: Reports, history and exports (FR-18, FR-19, FR-21, FR-25; TC-18, TC-19, TC-21, TC-25)

  Background:
    Given a radiologist "r@clinic.example"

  Scenario: A signed PDF report has every section
    Given an analysed case PT-2026-0601 with right 0.9289 accepted by "r@clinic.example"
    When "r@clinic.example" signs the report with impression "Irregular density, right breast. Recommend biopsy."
    Then the PDF was made within 5 seconds
    And the PDF text contains "MII screening report", "PT-2026-0601", "High priority", "Accepted by reader", "Recommend biopsy", "mii-cbis-3.0", "Decision support output", "R-CC"
    And the stored PDF is encrypted

  Scenario: A report can't be signed before the review
    Given an analysed case PT-2026-0602 with right 0.40 not yet reviewed
    When "r@clinic.example" signs the report with impression "Pending."
    Then signing is refused with "Accept or override"

  Scenario: History search over 10,000 finalised cases
    Given 10000 finalised cases, every 10th one an override
    When the history is searched for overrides
    Then 1000 matches exist and the first 200 are returned within 2 seconds
    And searching for one case code returns exactly that case

  Scenario: The results export is de-identified
    Given an analysed case PT-2026-0603 with right 0.9289 accepted by "r@clinic.example"
    When the results are exported
    Then the CSV has a case hash and no patient code, case code or reviewer name
    And the same case always gets the same hash

  Scenario: The model card matches the active bundle for every role
    Given an analysed case PT-2026-0604 with right 0.9289 accepted by "r@clinic.example"
    Then the active model card names "mii-cbis-3.0" and shows thresholds 0.165 and 0.504
