pipeline {
  agent any

  triggers {
    // Poll SCM every 2 minutes for local laptop Jenkins; also run nightly eval at 02:00
    pollSCM('H/2 * * * *')
    cron('0 2 * * *')
  }

  environment {
    TAG = "${env.GIT_COMMIT ? env.GIT_COMMIT.take(7) : 'dev'}"
    REGISTRY = "${env.IMAGE_REGISTRY ?: 'localhost:5000'}"
    NAMESPACE = "idea-validator"
    SERVICES = "gateway verdict tools kb analyst scorer critic agentops orchestrator scouts model_server"
  }

  stages {
    stage('Build') {
      steps {
        sh '''
          for svc in ${SERVICES}; do
            docker build -f services/$svc/Dockerfile -t ${REGISTRY}/${svc}:${TAG} .
          done
        '''
      }
    }

    stage('Push') {
      steps {
        sh './scripts/push_images.sh ${TAG} ${REGISTRY}'
      }
    }

    stage('Deploy') {
      steps {
        sh '''
          kubectl apply -f k8s/00-namespace.yaml
          kubectl apply -f k8s/01-configmap.yaml
          for svc in ${SERVICES}; do
            if [ "$svc" = "scouts" ]; then
              kubectl set image cronjob/scout-hn scout=${REGISTRY}/scouts:${TAG} -n ${NAMESPACE}
              continue
            fi
            dep=$(echo "$svc" | tr '_' '-')
            kubectl set image deploy/$dep $dep=${REGISTRY}/${svc}:${TAG} -n ${NAMESPACE}
          done
          for dep in gateway orchestrator verdict; do
            kubectl rollout status deploy/$dep -n ${NAMESPACE} --timeout=180s
          done
        '''
      }
    }

    stage('Smoke') {
      steps {
        sh './scripts/smoke_test.sh ${NAMESPACE}'
      }
    }

    stage('Eval') {
      when {
        triggeredBy 'TimerTrigger'
      }
      steps {
        sh '''
          kubectl delete job eval-job -n ${NAMESPACE} --ignore-not-found
          kubectl apply -f k8s/05-cronjobs-and-jobs.yaml -n ${NAMESPACE}
          ./scripts/check_eval.sh ${NAMESPACE}
        '''
      }
    }
  }

  post {
    failure {
      echo 'Pipeline failed, nothing promoted. To rollback: kubectl rollout undo deploy/gateway -n idea-validator'
    }
  }
}
