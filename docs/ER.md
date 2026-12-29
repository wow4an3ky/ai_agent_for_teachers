# ER-диаграмма

Создана автоматически: `python scripts/gen_er_diagram.py`.

```mermaid
erDiagram
    groups ||--o{ assignments : "group_id"
    assignments ||--o{ rubrics : "assignment_id"
    submissions ||--o{ evaluation_results : "submission_id"
    assignments ||--o{ similarity_findings : "assignment_id"
    submissions ||--o{ similarity_findings : "submission_a_id"
    submissions ||--o{ similarity_findings : "submission_b_id"
    submissions ||--o{ integrity_signals : "submission_id"
    submissions ||--o{ integrity_reviews : "submission_id"
    submissions ||--o{ oral_defense_checks : "submission_id"
    students ||--o{ style_profiles : "student_id"
    submissions ||--o{ submission_fingerprints : "submission_id"
    students ||--o{ enrollments : "student_id"
    groups ||--o{ enrollments : "group_id"
    submissions ||--o{ sandbox_runs : "submission_id"
    students ||--o{ submissions : "student_id"
    assignments ||--o{ submissions : "assignment_id"
    emails ||--o{ submissions : "email_id"
    submissions ||--o{ attachments : "submission_id"
    submissions ||--o{ processing_events : "submission_id"
    assignments {
        int id PK
        string code
        string title
        string description
        int group_id FK
        datetime deadline_utc
        string deadline_tz
        int grace_minutes
        float max_score
        float late_penalty_percent_per_day
        string late_policy
        string counted_attempt_policy
        string starter_code_path
        json allowed_imports_json
        string tests_path
        string tests_sha256
    }
    rubrics {
        int id PK
        int assignment_id FK
        json criteria_json
        int version
    }
    evaluation_results {
        int id PK
        int submission_id FK
        int rubric_version
        float score
        json result_json
        string review_status
    }
    similarity_findings {
        int id PK
        int assignment_id FK
        int submission_a_id FK
        int submission_b_id FK
        string method
        float score
        json matched_fragments_json
        string detector_version
    }
    integrity_signals {
        int id PK
        int submission_id FK
        string signal_type
        string level
        float score
        json evidence_json
        string explanation
        string limitations
        string detector_version
    }
    integrity_reviews {
        int id PK
        int submission_id FK
        string status
        string teacher_decision
        string comment
        string decided_by
        datetime decided_at
    }
    oral_defense_checks {
        int id PK
        int submission_id FK
        json questions_json
        string outcome
        string notes
    }
    style_profiles {
        int id PK
        int student_id FK
        json features_json
        int based_on_n
        datetime updated_at
    }
    submission_fingerprints {
        int id PK
        int submission_id FK
        string kind
        json items_json
        int token_count
        json features_json
        int normalizer_version
    }
    retention_log {
        int id PK
        string entity_type
        int entity_id
        string action
    }
    pipeline_runs {
        int id PK
        string trigger
        string status
        datetime finished_at
        json steps_json
        string error
    }
    groups {
        int id PK
        string name
        string course
    }
    students {
        int id PK
        string full_name
        string email
        string email_normalized
    }
    enrollments {
        int id PK
        int student_id FK
        int group_id FK
        datetime active_from
        datetime active_to
    }
    sandbox_runs {
        int id PK
        int submission_id FK
        string status
        int passed
        int failed
        int errors
        int skipped
        int total
        int duration_ms
        int exit_code
        json report_json
        string output_tail
        string tests_sha256
        string image
    }
    emails {
        int id PK
        string provider
        string external_message_id
        string rfc_message_id
        string sender
        string reply_to
        string subject
        datetime received_at
        string auth_status
        json auth_results_json
        string processing_status
    }
    submissions {
        int id PK
        int student_id FK
        int assignment_id FK
        int email_id FK
        int attempt_no
        string status
        datetime submitted_at
        bool is_late
        int late_minutes
        bool is_counted
        datetime integrity_analyzed_at
    }
    attachments {
        int id PK
        int submission_id FK
        string filename
        string mime_type
        int size_bytes
        string sha256
        string storage_path
        json file_metadata_json
        string extracted_text_path
    }
    processing_events {
        int id PK
        int submission_id FK
        string stage
        string status
        json details_json
    }
```

