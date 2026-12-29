// Declarative pipeline. Needs an agent labelled "docker" with Docker Compose, make and Python 3.
// The quality gate inside `make demo` decides known-good: a rejected build never replaces it.
// Add this repo in Jenkins as a global shared library named "lab" (it provides labReport).
@Library('lab') _

pipeline {
    agent { label 'docker' }
    options { timeout(time: 30, unit: 'MINUTES'); disableConcurrentBuilds() }
    stages {
        stage('Checkout') { steps { checkout scm } }
        stage('Checks') {
            parallel {
                stage('Python') { steps { sh 'make test' } }
                stage('Web') { steps { sh 'docker run --rm -v "$PWD/web":/w -w /w node:24-alpine sh -c "npm ci && npx tsc --noEmit && npx jest"' } }
            }
        }
        stage('Build firmware and validate on QEMU') { steps { sh 'make demo' } }
        stage('Publish') {
            steps {
                labReport(out: 'artifacts')
                archiveArtifacts artifacts: 'artifacts/*', fingerprint: true
            }
        }
    }
    post {
        failure { sh 'docker compose logs --no-color > compose.log || true'; archiveArtifacts artifacts: 'compose.log', allowEmptyArchive: true }
        always { sh 'make down || true' }
    }
}
