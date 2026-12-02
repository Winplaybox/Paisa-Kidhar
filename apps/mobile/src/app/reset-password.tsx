import { Redirect } from 'expo-router';

// Password reset is handled by Firebase's hosted page (link in the email). Old links land here → sign-in.
export default function ResetPassword() {
  return <Redirect href="/sign-in" />;
}
