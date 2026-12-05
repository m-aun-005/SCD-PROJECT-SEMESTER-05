// Delivery pipeline (Guide §8.2): checkout, build + tag by commit SHA, push, deploy, smoke test,
// and (nightly) full evaluation compared with eval/baseline.json.
// A failure before Deploy means nothing is deployed; a failure after Deploy rolls the
// Deployments back to the previous revision.
//
// Jenkins setup (docs/deployment-guide.md, part 6):
//   - global env var REGISTRY, e.g. docker.io/<dockerhub-user>
//   - credential "dockerhub" (username + access token) and secret file "kubeconfig"
pipeline {
  agent any
  options {
    timestamps()
    disableConcurrentBuilds()
  }
  parameters {
    booleanParam(name: 'RUN_NIGHTLY_EVAL', defaultValue: false,
                 description: 'Run the nightly checks after smoke tests on this build')
  }
  triggers {
    pollSCM('H/2 * * * *')   // a GitHub webhook cannot reach a laptop, so poll every 2 minutes
    cron('H 2 * * *')        // nightly evaluation
  }
  environment {
    NAMESPACE = 'idea-validator'
    SERVICES  = 'gateway verdict tools kb analyst scorer critic agentops orchestrator ideation validators scouts model_server ui'
    DEPLOYS   = 'gateway verdict tools kb analyst scorer critic agentops orchestrator ideation validators model-server ui'
  }
  stages {
    stage('Checkout') {
      steps {
        checkout scm
        script {
          env.TAG = sh(script: 'git rev-parse --short HEAD', returnStdout: true).trim()
          env.REGISTRY = env.REGISTRY ?: 'local'
          echo "Building ${env.REGISTRY}/<service>:${env.TAG}"
        }
      }
    }

    stage('Build') {
      steps {
        sh 'for svc in $SERVICES; do docker build -f services/$svc/Dockerfile -t $REGISTRY/$svc:$TAG . ; done'
      }
    }

    stage('Push') {
      steps {
        withCredentials([usernamePassword(credentialsId: 'dockerhub',
                                          usernameVariable: 'DH_USER', passwordVariable: 'DH_TOKEN')]) {
          sh '''
            echo "$DH_TOKEN" | docker login -u "$DH_USER" --password-stdin
            ./scripts/push_images.sh "$TAG" "$REGISTRY" "$SERVICES"
          '''
        }
      }
    }

    stage('Deploy') {
      steps {
        withCredentials([file(credentialsId: 'kubeconfig', variable: 'KUBECONFIG')]) {
          sh '''
            scripts/render_manifests.sh "$REGISTRY" "$TAG" rendered
            kubectl apply -f rendered/01-configmap.yaml
            kubectl apply -f rendered/04-services-deployments.yaml
            kubectl apply -f rendered/11-ui.yaml
            for dep in $DEPLOYS; do
              image_name=$(printf '%s' "$dep" | tr '-' '_')
              kubectl set image deploy/$dep $dep=$REGISTRY/$image_name:$TAG -n $NAMESPACE
            done
            for cj in scout-hn scout-github scout-yc; do
              kubectl set image cronjob/$cj scout=$REGISTRY/scouts:$TAG -n $NAMESPACE
            done
          '''
          script { env.DEPLOYED = 'true' }
          sh 'for dep in $DEPLOYS; do kubectl rollout status deploy/$dep -n $NAMESPACE --timeout=180s; done'
        }
      }
    }

    stage('Smoke') {
      steps {
        withCredentials([file(credentialsId: 'kubeconfig', variable: 'KUBECONFIG')]) {
          sh './scripts/smoke_test.sh $NAMESPACE'
        }
      }
    }

    stage('Eval') {
      when {
        anyOf {
          triggeredBy 'TimerTrigger'
          expression { params.RUN_NIGHTLY_EVAL }
        }
      }
      steps {
        withCredentials([file(credentialsId: 'kubeconfig', variable: 'KUBECONFIG')]) {
          sh '''
            kubectl delete job eval-job -n $NAMESPACE --ignore-not-found
            kubectl apply -f rendered/10-eval-job.yaml
            ./scripts/check_eval.sh $NAMESPACE
          '''
        }
      }
    }
  }

  post {
    failure {
      script {
        if (env.DEPLOYED == 'true') {
          withCredentials([file(credentialsId: 'kubeconfig', variable: 'KUBECONFIG')]) {
            sh 'for dep in $DEPLOYS; do kubectl rollout undo deploy/$dep -n $NAMESPACE || true; done'
          }
          echo 'Pipeline failed after deploy: Deployments rolled back to the previous revision.'
        } else {
          echo 'Pipeline failed before deploy: nothing was deployed.'
        }
      }
    }
  }
}
