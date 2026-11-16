import requests

url = 'https://api.open-meteo.com/v1/forecast'
params = {
    'latitude': 55.75,
    'longitude': 37.62,
    'current_weather': True
}

response = requests.get(url, params=params)

if response.status_code == 200:
    data = response.json()
    weather = data.get('current_weather')

    if weather is not None:
        print('Температура:', weather.get('temperature'), '°C')
        print('Ветер:', weather.get('windspeed'), 'км/ч')
    else:
        print('В ответе нет current_weather')
else:
    print('Ошибка запроса:', response.status_code)