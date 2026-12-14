pipeline {
    agent any
    
    environment {
        IMAGE_NAME = 'aiot-firmware-test'
        DEFAULT_HW_DEVICE_ARGS = '--device /dev/ttyUSB0 --device /dev/ttyACM0'
    }
    
    stages {
        stage('Checkout') {
            steps {
                checkout scm
            }
        }
        
        stage('Build Image') {
            steps {
                timeout(time: 20, unit: 'MINUTES') {
                    retry(2) {
                        sh 'docker build -t ${IMAGE_NAME} .'
                    }
                }
            }
        }

        stage('Generate Run Metadata') {
            steps {
                timeout(time: 10, unit: 'MINUTES') {
                    retry(2) {
                        sh '''
                            docker run --rm \
                                -e JOB_NAME \
                                -e BUILD_NUMBER \
                                -e BUILD_URL \
                                -e BRANCH_NAME \
                                -e GIT_COMMIT \
                                -e AIOT_FIRMWARE_VERSION \
                                -e AIOT_DEVICE_SN \
                                -e AIOT_DEVICE_MODEL \
                                -v $(pwd):/app \
                                ${IMAGE_NAME} \
                                python scripts/gen_run_metadata.py \
                                --config ${AIOT_CONFIG_FILE:-config/test_config.yaml} \
                                --output reports/run_metadata.json
                        '''
                    }
                }
            }
        }

        stage('Contract Check') {
            steps {
                timeout(time: 10, unit: 'MINUTES') {
                    retry(2) {
                        sh '''
                            docker run --rm \
                                ${IMAGE_NAME} \
                                pytest --collect-only -q \
                                --aiot-config-file ${AIOT_CONFIG_FILE:-config/test_config.yaml} \
                                --aiot-contract-check strict \
                                -m "not hardware and not wifi and not ble and not integration"
                        '''
                    }
                }
            }
        }
        
        stage('Unit Tests') {
            steps {
                timeout(time: 30, unit: 'MINUTES') {
                    retry(2) {
                        sh '''
                            docker run --rm \
                                -v $(pwd)/reports:/app/reports \
                                ${IMAGE_NAME} \
                                pytest testcases/unit testcases/protocols -v -m "not hardware and not wifi and not ble and not integration" \
                                --aiot-config-file ${AIOT_CONFIG_FILE:-config/test_config.yaml} \
                                --aiot-contract-check strict \
                                --alluredir=reports/allure-results
                        '''
                    }
                }
            }
        }

        stage('Performance Tests') {
            steps {
                timeout(time: 30, unit: 'MINUTES') {
                    retry(2) {
                        sh '''
                            docker run --rm \
                                -v $(pwd)/reports:/app/reports \
                                ${IMAGE_NAME} \
                                pytest testcases/performance -v -m "performance" \
                                --aiot-config-file ${AIOT_CONFIG_FILE:-config/test_config.yaml} \
                                --aiot-contract-check strict \
                                --alluredir=reports/allure-results
                        '''
                    }
                }
            }
        }
        
        stage('Integration Tests') {
            steps {
                timeout(time: 45, unit: 'MINUTES') {
                    retry(2) {
                        sh '''
                            docker run --rm \
                                -v /dev:/dev \
                                --privileged \
                                -v $(pwd)/reports:/app/reports \
                                ${IMAGE_NAME} \
                                pytest testcases/integration -v -m "integration" \
                                --aiot-config-file ${AIOT_CONFIG_FILE:-config/test_config.yaml} \
                                --aiot-contract-check strict \
                                --alluredir=reports/allure-results
                        '''
                    }
                }
            }
        }
        
        stage('Hardware Tests') {
            when {
                branch 'main'
            }
            steps {
                timeout(time: 60, unit: 'MINUTES') {
                    retry(2) {
                        sh '''
                            docker run --rm \
                                -v /dev:/dev \
                                --privileged \
                                ${AIOT_DOCKER_HW_DEVICES:-${DEFAULT_HW_DEVICE_ARGS}} \
                                -v $(pwd)/reports:/app/reports \
                                ${IMAGE_NAME} \
                                pytest testcases/unit testcases/integration -v -m "hardware" \
                                --aiot-config-file ${AIOT_CONFIG_FILE:-config/test_config.yaml} \
                                --aiot-contract-check strict \
                                --alluredir=reports/allure-results
                        '''
                    }
                }
            }
        }
        
        stage('WiFi Tests') {
            when {
                branch 'main'
            }
            steps {
                timeout(time: 30, unit: 'MINUTES') {
                    retry(2) {
                        sh '''
                            docker run --rm \
                                --privileged \
                                --network host \
                                -v $(pwd)/reports:/app/reports \
                                ${IMAGE_NAME} \
                                pytest testcases/protocols -v -m "wifi" \
                                --aiot-config-file ${AIOT_CONFIG_FILE:-config/test_config.yaml} \
                                --aiot-contract-check strict \
                                --alluredir=reports/allure-results
                        '''
                    }
                }
            }
        }
        
        stage('Generate Report') {
            steps {
                timeout(time: 10, unit: 'MINUTES') {
                    retry(2) {
                        allure includeProperties: false, jdk: '', 
                               results: [[path: 'reports/allure-results']]
                    }
                }
            }
        }
    }
    
    post {
        always {
            archiveArtifacts artifacts: 'reports/**/*', allowEmptyArchive: true
            cleanWs()
        }
        
        failure {
            emailext(
                subject: "Build Failed: ${env.JOB_NAME} #${env.BUILD_NUMBER}",
                body: "Build failed. Check the console output at ${env.BUILD_URL}",
                to: 'team@example.com'
            )
        }
    }
}
