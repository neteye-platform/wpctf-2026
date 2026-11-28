use serde::{Deserialize, Serialize};
use sqlparser::{
    ast::{Statement, Visit, Visitor},
    dialect::GenericDialect,
    parser::Parser,
};
use std::ops::ControlFlow;

use axum::{
    Json, Router,
    extract::DefaultBodyLimit,
    http::StatusCode,
    response::{IntoResponse, Response},
    routing::{get, post},
};
use serde_json::{Value, json};
use std::{process::Stdio, time::Duration};
use tokio::process::Command;

#[derive(Deserialize, Serialize)]
pub struct Query {
    pub sql: String,
}

pub fn checked_sql(sql: &str) -> Result<String, String> {
    let statements = Parser::parse_sql(&GenericDialect {}, sql).map_err(|e| e.to_string())?;
    if statements.len() != 1 {
        return Err("submit exactly one statement".into());
    }
    struct Blacklist;
    impl Visitor for Blacklist {
        type Break = ();
        fn pre_visit_statement(&mut self, statement: &Statement) -> ControlFlow<()> {
            if matches!(
                statement,
                Statement::Copy { .. }
                    | Statement::Insert(_)
                    | Statement::Update(_)
                    | Statement::Delete(_)
                    | Statement::CreateFunction(_)
                    | Statement::Directory { .. }
                    | Statement::Drop { .. }
                    | Statement::Truncate(_)
                    | Statement::AlterTable { .. }
            ) {
                ControlFlow::Break(())
            } else {
                ControlFlow::Continue(())
            }
        }
    }
    if statements[0].visit(&mut Blacklist).is_break() {
        return Err("statement blocked by policy".into());
    }
    Ok(statements[0].to_string())
}

async fn query(Json(input): Json<Query>) -> Response {
    let sql = match checked_sql(&input.sql) {
        Ok(sql) => sql,
        Err(error) => {
            return (StatusCode::BAD_REQUEST, Json(json!({"error": error}))).into_response();
        }
    };
    let execution = Command::new("/datafusion-cli")
        .args([
            "--quiet",
            "--format",
            "json",
            "--memory-limit",
            "512m",
            "--command",
        ])
        .arg(sql)
        .stdin(Stdio::null())
        .kill_on_drop(true)
        .output();
    let output = match tokio::time::timeout(Duration::from_secs(15), execution).await {
        Ok(Ok(output)) => output,
        Ok(Err(_)) => {
            return (
                StatusCode::INTERNAL_SERVER_ERROR,
                Json(json!({"error": "query engine unavailable"})),
            )
                .into_response();
        }
        Err(_) => {
            return (
                StatusCode::REQUEST_TIMEOUT,
                Json(json!({"error": "query timed out"})),
            )
                .into_response();
        }
    };
    if !output.status.success() {
        let error = format!(
            "{}{}",
            String::from_utf8_lossy(&output.stdout),
            String::from_utf8_lossy(&output.stderr)
        );
        return (StatusCode::BAD_REQUEST, Json(json!({"error": error.trim()})))
            .into_response();
    }
    let results = serde_json::Deserializer::from_slice(&output.stdout)
        .into_iter::<Value>()
        .collect::<Result<Vec<_>, _>>();
    match results {
        Ok(results) => Json(json!({"results": results})).into_response(),
        Err(_) => (
            StatusCode::INTERNAL_SERVER_ERROR,
            Json(json!({"error": "invalid engine response"})),
        )
            .into_response(),
    }
}

#[tokio::main]
async fn main() -> anyhow::Result<()> {
    let app = Router::new()
        .route("/health", get(|| async { "ok\n" }))
        .route("/query", post(query))
        .layer(DefaultBodyLimit::max(128 * 1024));
    let listener = tokio::net::TcpListener::bind("0.0.0.0:8080").await?;
    axum::serve(listener, app).await?;
    Ok(())
}
