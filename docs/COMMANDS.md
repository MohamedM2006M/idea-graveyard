# Idea Graveyard — Commands (copy & paste)

Run every command from inside the `idea-graveyard` folder.

## 0. تجهيز الجهاز (مرة واحدة بس)

اتأكد إن كل الأدوات موجودة. لو أي أمر طلع error، نفّذ أوامر التسطيب اللي تحته.

**اتأكد من Docker و Compose**

```bash
docker --version
docker compose version
```

**اتأكد من minikube و kubectl**

```bash
minikube version
kubectl version --client
```

**لو minikube مش متسطب**

```bash
curl -LO https://storage.googleapis.com/minikube/releases/latest/minikube-linux-amd64
sudo install minikube-linux-amd64 /usr/local/bin/minikube
```

**لو kubectl مش متسطب**

```bash
V=$(curl -L -s https://dl.k8s.io/release/stable.txt)
curl -LO "https://dl.k8s.io/release/$V/bin/linux/amd64/kubectl"
sudo install kubectl /usr/local/bin/kubectl
```

**لو docker بيطلب sudo كل شوية**

```bash
sudo usermod -aG docker $USER
newgrp docker
```

## 1. هات المشروع من GitHub

محمد هيبعتلك لينك الريبو. حط اللينك مكان اللي تحت.

**انسخ المشروع وادخل الفولدر**

```bash
git clone https://github.com/YOUR_GITHUB_USERNAME/idea-graveyard.git
cd idea-graveyard
```

**شوف الملفات**

```bash
ls -la
ls k8s
```

## A. Dockerfile والـ Custom Image

بنبني image خاصة بينا من الـ Dockerfile، باسم واضح وtag.

**ابني الـ image**

```bash
docker build -t idea-graveyard-app:1.0 .
```

**اعرض الـ image (للمهندسة)**

```bash
docker images idea-graveyard-app
```

## B. Network و Volume وتشغيل الكونتينرز يدوي

هنا بنعمل كل حاجة بإيدينا عشان المهندسة تشوف إننا فاهمين: network خاصة، volume للداتابيز، والداتابيز في كونتينر لوحده.

**اعمل custom bridge network**

```bash
docker network create --driver bridge graveyard-net
```

**اعمل Named Volume للداتا**

```bash
docker volume create graveyard-data
```

**شغّل الداتابيز (اسم الكونتينر db)**

```bash
docker run -d --name db --network graveyard-net \
  --env-file db.env \
  -v graveyard-data:/var/lib/postgresql/data \
  postgres:16-alpine
```

**اعمل فولدر اللوجز (للـ Bind Mount)**

```bash
mkdir -p logs
```

**شغّل الأبلكيشن من الـ image بتاعتنا**

```bash
docker run -d --name graveyard-app --network graveyard-net \
  -p 5000:5000 --env-file app.env \
  -v "$(pwd)/logs:/app/logs" \
  idea-graveyard-app:1.0
```

**اعرض الكونتينرز الشغالة**

```bash
docker ps
```

**اتأكد إن الأبلكيشن شغال ومتوصل بالداتابيز**

```bash
curl http://localhost:5000/health
```

## B2. افتح الموقع وجرّب

افتح Firefox جوه الـ VM على العنوان ده، وادفن فكرة أو اتنين، ودوس «الله يرحمها».

**العنوان**

```bash
http://localhost:5000
```

**أو ادفن فكرة من التيرمنال**

```bash
curl -X POST http://localhost:5000/api/ideas \
  -H "Content-Type: application/json" \
  -d '{"title":"Uber for camels","cause_of_death":"No camels","buried_by":"Abdullah"}'
```

**اعرض كل الأفكار المدفونة**

```bash
curl http://localhost:5000/api/ideas
```

## D. Networking: الأبلكيشن بيكلم الداتابيز بالاسم

الأبلكيشن متوصل بـ DB_HOST=db (اسم الكونتينر) مش IP.

**اعرض الكونتينرين جوه نفس الـ network**

```bash
docker network inspect graveyard-net
```

**اثبت إن الاسم db بيتحول لـ IP جوه الشبكة**

```bash
docker exec graveyard-app getent hosts db
```

**اعرض متغيرات الاتصال جوه الكونتينر**

```bash
docker exec graveyard-app env | grep DB_
```

## C. اختبار الـ Named Volume (الداتا مبتموتش)

هنمسح كونتينر الداتابيز خالص ونرجّعه، والأفكار المدفونة لازم تفضل موجودة.

**اعرض الأفكار قبل المسح**

```bash
curl http://localhost:5000/api/ideas
```

**امسح كونتينر الداتابيز**

```bash
docker rm -f db
```

**اتأكد إنه اتمسح**

```bash
docker ps -a
```

**رجّعه بنفس الأمر ونفس الـ volume**

```bash
docker run -d --name db --network graveyard-net \
  --env-file db.env \
  -v graveyard-data:/var/lib/postgresql/data \
  postgres:16-alpine
```

**استنى 5 ثواني وبعدين اعرض الأفكار تاني**

```bash
sleep 5
curl http://localhost:5000/api/ideas
```

**اعرض الـ volume**

```bash
docker volume inspect graveyard-data
```

## C2. الـ Bind Mount

فولدر logs اللي على جهازك متوصل بـ /app/logs جوه الكونتينر. اللي بيتكتب في ناحية بيبان في التانية.

**الأبلكيشن بيكتب لوج، وانت بتقراه من جهازك**

```bash
cat logs/graveyard.log
```

**اكتب ملف من جهازك**

```bash
echo "hello from the host" > logs/from-host.txt
```

**اقراه من جوه الكونتينر**

```bash
docker exec graveyard-app cat /app/logs/from-host.txt
```

## X. تنضيف قبل Compose

بنشيل الكونتينرز اليدوي عشان البورت 5000 يفضى. الـ volume نسيبه.

**امسح الكونتينرز والـ network**

```bash
docker rm -f graveyard-app db
docker network rm graveyard-net
```

## E. Docker Compose

دلوقتي نفس كل اللي فات بأمر واحد من compose.yaml.

**شغّل المشروع كله**

```bash
docker compose up -d --build
```

**اعرض الخدمات (inspect)**

```bash
docker compose ps
docker compose images
```

**اعرض اللوجز**

```bash
docker compose logs app --tail 20
```

**اعرض الـ volume والـ network بتوع Compose**

```bash
docker volume ls
docker network ls
docker network inspect idea-graveyard_graveyard-net
```

**ادفن فكرة جديدة**

```bash
curl -X POST http://localhost:5000/api/ideas \
  -H "Content-Type: application/json" \
  -d '{"title":"Judgy fridge","cause_of_death":"Too honest","buried_by":"Compose"}'
```

**وقّف المشروع (stop)**

```bash
docker compose stop
docker compose ps -a
```

**شغّله تاني واتأكد إن الداتا موجودة**

```bash
docker compose start
sleep 5
curl http://localhost:5000/api/ideas
```

**شيله خالص (من غير -v !)**

```bash
docker compose down
```

**رجّعه واتأكد إن الداتا لسه موجودة**

```bash
docker compose up -d
sleep 8
curl http://localhost:5000/api/ideas
```

**في الآخر خالص: وقّفه عشان نروح Kubernetes**

```bash
docker compose down
```

## F. Kubernetes على Minikube

نفس الأبلكيشن والداتابيز بس على Kubernetes.

**شغّل minikube**

```bash
minikube start --driver=docker
```

**دخّل الـ image بتاعتنا جوه minikube**

```bash
minikube image load idea-graveyard-app:1.0
minikube image ls | grep idea-graveyard
```

**طبّق كل ملفات الـ YAML**

```bash
kubectl apply -f k8s/
```

**استنى لحد ما الـ Pods تبقى Ready**

```bash
kubectl wait --for=condition=ready pod -l app=graveyard-db --timeout=180s
kubectl wait --for=condition=ready pod -l app=graveyard-app --timeout=180s
```

**اعرض Pods و Deployments و Services**

```bash
kubectl get pods -o wide
kubectl get deployments
kubectl get services
```

**اعرض الـ labels والـ selectors**

```bash
kubectl get pods --show-labels
kubectl describe service graveyard-app
kubectl describe service db
```

**هات لينك الأبلكيشن (NodePort)**

```bash
minikube service graveyard-app --url
```

**خزّن اللينك واختبره**

```bash
URL=$(minikube service graveyard-app --url)
curl $URL/health
```

**اثبت إن الأبلكيشن بيكلم الداتابيز بالـ Service name**

```bash
kubectl exec deploy/graveyard-app -- getent hosts db
kubectl get endpoints db
```

## F2. Scaling: نكبّر لـ 3 نسخ

ده أحلى جزء في الديمو. كل request بيرجع اسم الـ Pod اللي خدمه.

**كبّر الأبلكيشن لـ 3**

```bash
kubectl scale deployment graveyard-app --replicas=3
```

**اتأكد**

```bash
kubectl get deployment graveyard-app
kubectl get pods -l app=graveyard-app
```

**شوف الـ load بيتوزع على الـ Pods**

```bash
for i in $(seq 1 10); do curl -s $URL/whoami; echo; done
```

## Z. لو حاجة باظت

**البورت 5000 مستخدم**

```bash
sudo lsof -i :5000
docker ps -a
```

**Permission denied في فولدر logs**

```bash
sudo chown -R $USER:$USER logs
```

**الأبلكيشن مش شغال: شوف اللوجز**

```bash
docker logs graveyard-app
docker compose logs app
```

**Pod فيه ErrImageNeverPull**

```bash
minikube image load idea-graveyard-app:1.0
kubectl rollout restart deployment graveyard-app
```

**Pod فيه CrashLoopBackOff**

```bash
kubectl logs deploy/graveyard-app
kubectl describe pod -l app=graveyard-app
```

**ابدأ Kubernetes من الأول**

```bash
kubectl delete -f k8s/
kubectl apply -f k8s/
```
