import 'package:ecosmart_app/screens/household/registration_screens.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

Widget _wrap(Widget child) => MaterialApp(home: Scaffold(body: SingleChildScrollView(child: child)));

void main() {
  testWidgets('pending registration shows waiting for approval', (tester) async {
    await tester.pumpWidget(_wrap(RegistrationStatusCard(
      registration: const {'status': 'PENDING', 'code': 'REG-000007', 'household_name': 'Uwase family', 'zone_name': 'Kimironko', 'address_line': 'KG 11 Ave'},
      onChanged: () {},
    )));
    expect(find.text('Waiting for approval'), findsOneWidget);
    expect(find.textContaining('Uwase family'), findsOneWidget);
    expect(find.text('Kimironko · KG 11 Ave'), findsOneWidget);
    expect(find.text('No GPS location yet'), findsOneWidget);
  });

  testWidgets('rejected registration shows the reason and a resend action', (tester) async {
    await tester.pumpWidget(_wrap(RegistrationStatusCard(
      registration: const {'status': 'REJECTED', 'rejection_reason': 'Address missing'},
      onChanged: () {},
    )));
    expect(find.text('Registration needs changes'), findsOneWidget);
    expect(find.textContaining('Address missing'), findsOneWidget);
    expect(find.text('Correct and resend'), findsOneWidget);
  });

  testWidgets('no registration asks for the home details', (tester) async {
    await tester.pumpWidget(_wrap(RegistrationStatusCard(registration: null, onChanged: () {})));
    expect(find.text('Tell us where you live'), findsOneWidget);
    expect(find.text('Add my home'), findsOneWidget);
  });

  test('home details serialise for the API', () {
    final d = HomeDetails.fromRegistration(const {'household_name': 'A', 'zone': 3, 'latitude': '-1.945', 'longitude': '30.12'});
    expect(d.toJson(), {
      'household_name': 'A', 'address_line': '', 'notes': '', 'zone': 3, 'latitude': '-1.945000', 'longitude': '30.120000',
    });
    expect(HomeDetails().toJson()['latitude'], isNull);
  });
}
